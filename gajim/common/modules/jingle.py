# This file is part of Gajim.
#
# Gajim is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published
# by the Free Software Foundation; version 3 only.
#
# Gajim is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Gajim. If not, see <http://www.gnu.org/licenses/>.


# Handles the jingle signalling protocol


# TODO:
# * things in XEP 0176, including:
#      - http://xmpp.org/extensions/xep-0176.html#protocol-restarts
#      - http://xmpp.org/extensions/xep-0176.html#fallback
# * XEP 0177 (raw udp)

# * UI:
#   - make state and codec information available to the user
#   - video integration
#   * config:
#     - codecs

from __future__ import annotations

from typing import Any
from typing import TYPE_CHECKING

import logging

import nbxmpp
from nbxmpp.namespaces import Namespace
from nbxmpp.protocol import Iq, JID
from nbxmpp.structs import IqProperties
from nbxmpp.structs import MessageProperties
from nbxmpp.structs import StanzaHandler

from gajim.common import app
from gajim.common import ged
from gajim.common import helpers
from gajim.common import types
from gajim.common.events import ServerExternalServicesInfo
from gajim.common.file_props import FileProp
from gajim.common.jingle_ft import JingleFileTransfer
from gajim.common.jingle_rtp import JingleAudio
from gajim.common.jingle_rtp import JingleVideo
from gajim.common.jingle_rtp import JingleRTPMedia
from gajim.common.jingle_rtp import JingleRTPOptions
from gajim.common.jingle_session import JingleSession
from gajim.common.jingle_session import JingleSessionKind
from gajim.common.jingle_session import JingleStates
from gajim.common.jingle_transport import JingleTransportIBB
from gajim.common.jingle_transport import JingleTransportSocks5
from gajim.common.modules.base import BaseModule

if TYPE_CHECKING:
    from gajim.common.modules.discovery import ExternalService

logger = logging.getLogger('gajim.c.m.jingle')


class Jingle(BaseModule):

    # dictionary: sessionid => JingleSession object
    _sessions: dict[str, JingleSession]
    # dictionary: (jid, iq stanza id) => JingleSession object,
    # one time callbacks
    __iq_responses: dict[tuple[str, str], JingleSession]
    # Information about the files we have transferred,
    # in case they need to be requested again.
    _files: list[dict[str, Any]]
    # STUN servers discovered by means of XEP-0215
    _stun_servers: list['ExternalService']

    def __init__(self, con: types.Client) -> None:
        BaseModule.__init__(self, con)

        self.handlers = [
            StanzaHandler(name='iq',
                          typ='result',
                          callback=self._on_jingle_iq),
            StanzaHandler(name='iq',
                          typ='error',
                          callback=self._on_jingle_iq),
            StanzaHandler(name='iq',
                          typ='set',
                          ns=Namespace.JINGLE,
                          callback=self._on_jingle_iq),

            StanzaHandler(name='message',
                          typ='chat',
                          ns=Namespace.JINGLE_MESSAGE,
                          callback=self._on_jingle_message),
        ]

        self._sessions = {}
        self.__iq_responses = {}
        self._files = []
        self._stun_servers = []

        self.register_events([
            ('server-external-services-info', ged.GUI2, self._on_external_services)
        ])

    def _on_external_services(self, event: ServerExternalServicesInfo):
        self._log.info('External services received')
        stun_servers = [
            svc
            for svc in event.info
            if svc.type == 'stun'
        ]

        for svc in stun_servers:
            self._log.info('STUN server discovered: %s', svc)
        if not stun_servers:
            self._log.warning('No STUN servers discovered')

        self._stun_servers = stun_servers

    def delete_jingle_session(self, sid: str) -> None:
        '''
        Remove a jingle session from a jingle stanza dispatcher
        '''
        if sid in self._sessions:
            # FIXME: Move this elsewhere?
            for content in list(self._sessions[sid].contents.values()):
                content.destroy()
            self._sessions[sid].callbacks = []
            del self._sessions[sid]

    def collect_jingle_session(self, sid: str) -> None:
        if (
                sid in self._sessions and
                self._sessions[sid].state == JingleStates.ENDED
        ):
            self.delete_jingle_session(sid)

    def _on_jingle_message(self,
                           _con: types.xmppClient,
                           stanza: nbxmpp.Message,
                           properties: MessageProperties
                           ) -> None:
        # validate this is a XEP-0353 stanza
        if not (
                properties.type.is_chat
                and set(stanza.getProperties()) <= {Namespace.JINGLE_MESSAGE, Namespace.HINTS}
        ):
            return

        self._log.info(f"XXX: XEP-0353: {stanza}")

        # parse intent
        intents = [
            node
            for node
            in stanza.getChildren()
            if node.namespace == Namespace.JINGLE_MESSAGE
        ]
        if len(intents) != 1:
            self._log.warning(f'XEP-0353: invalid message: {len(intents)} != 1 intents')
            return
        intent = intents.pop()
        sid = intent.getAttr('id')

        if sid not in self._sessions:
            session = JingleSession(
                self._con,
                kind=JingleSessionKind.RTP,
                jid=properties.jid.bare,
                weinitiate=False,
                sid=sid,
            )
            pass
        else:
            self._sessions[sid].on_stanza(stanza)

        self.collect_jingle_session(sid)


    def _on_jingle_iq(self,
                      _con: types.xmppClient,
                      stanza: Iq,
                      _properties: IqProperties
                      ) -> None:
        '''
        The jingle stanza dispatcher

        Route jingle stanza to proper JingleSession object, or create one if it
        is a new session.

        TODO: Also check if the stanza isn't an error stanza, if so route it
        adequately.
        '''
        # get data
        try:
            jid = helpers.get_full_jid_from_iq(stanza)
        except helpers.InvalidFormat:
            logger.warning('Invalid JID: %s, ignoring it', stanza.getFrom())
            return

        id_ = stanza.getID()
        if (jid, id_) in self.__iq_responses:
            self.__iq_responses[(jid, id_)].on_stanza(stanza)
            del self.__iq_responses[(jid, id_)]
            raise nbxmpp.NodeProcessed

        # a jingle element is not necessary in iq-result stanza
        # don't check for that
        jingle = stanza.getTag('jingle')
        if not jingle:
            for sesn in self._sessions.values():
                if id_ in sesn.iq_ids:
                    sesn.on_stanza(stanza)
            return

        # do we need to create a new session
        sid = jingle.getAttr('sid')
        if sid not in self._sessions:
            # TODO: tie-breaking and other things...
            # FIXME: this might be a file transfer session
            #        we only determine this in __on_session_initiate()
            session = JingleSession(
                self._con,
                kind=JingleSessionKind.RTP,
                jid=jid,
                weinitiate=False,
                iq_id=id_,
                sid=sid,
            )
            self._sessions[sid] = session
        else:
            self._sessions[sid].collect_iq_id(id_)

        # session always exists by this point
        self._sessions[sid].on_stanza(stanza)

        # Delete invalid/unneeded sessions
        self.collect_jingle_session(sid)
        raise nbxmpp.NodeProcessed

    def get_av_options(self, *, jids: list[str|JID]) -> JingleRTPOptions:
        module = self._con.get_module('Contacts')
        contacts = (
            module.get_contact(jid) for jid in jids
        )
        return JingleRTPOptions(
            dtls=app.is_installed('AV_DTLS') and any(
                c.supports(Namespace.JINGLE_DTLS) for c in contacts
            ),
        )

    def upgrade_av(self, session: JingleSession, jids: list[str|JID], media: set[JingleRTPMedia]):
        for c in media - session.get_media():
            content = {
                'audio': JingleAudio,
                'video': JingleVideo,
            }[c](session=session, options=self.get_av_options(jids=jids))
            session.add_content(c, content)

    def start_av(self, *, jid: JID, resources: list[JID], media: set[JingleRTPMedia]):
        """
        Start a call to `jid` using any of the `resources`, or upgrade an
        existing call to `jid` if there is any.
        TODO: decouple "start call" from "upgrade call"

        :param jid: bare JID of the other party
        :param resources: available resource JIDs of the other party
        :param media: which contents to add to the session
        """
        assert jid.is_bare
        assert not any(r.is_bare for r in resources)
        assert len(resources) != 0

        session = self.find_jingle_session(
            jid=jid,
            kind=JingleSessionKind.RTP,
            media=media,
        )
        if session is not None:
            assert session.state != JingleStates.ENDED
            self.upgrade_av(session, [session.peerjid], media)
            return session.sid

        # FIXME: this is a stub, implement actual session initiation
        session = JingleSession(
            self._con,
            kind=JingleSessionKind.RTP,
            jid=str(resources[0]),
            weinitiate=True,
        )
        self.upgrade_av(session, resources, media)
        self._sessions[session.sid] = session
        session.start_session()
        return session.sid

    def start_audio(self, *, jid: JID, resources: list[JID]) -> str:
        assert jid.is_bare
        assert not any(r.is_bare for r in resources)
        return self.start_av(jid=jid, resources=resources, media={'audio'})

    def start_video(self, *, jid: JID, resources: list[JID]) -> str:
        assert jid.is_bare
        assert not any(r.is_bare for r in resources)
        return self.start_av(jid=jid, resources=resources, media={'video'})

    def start_audio_video(self, *, jid: JID, resources: list[JID]) -> str:
        assert jid.is_bare
        assert not any(r.is_bare for r in resources)
        return self.start_av(jid=jid, resources=resources, media={'audio', 'video'})

    def start_file_transfer(self,
                            jid: str,
                            file_props: FileProp,
                            request: bool = False
                            ) -> str | None:
        logger.info('start file transfer with file: %s', file_props)
        jingle = JingleSession(
            self._con,
            kind=JingleSessionKind.FILE_TRANSFER,
            jid=jid,
            weinitiate=True,
            werequest=request,
        )
        self._sessions[jingle.sid] = jingle
        file_props.sid = jingle.sid

        contact = self._con.get_module('Contacts').get_contact(jid)
        file_props.algo = self.__hash_support(contact)

        if contact.supports(Namespace.JINGLE_BYTESTREAM):
            transport = JingleTransportSocks5()
        elif contact.supports(Namespace.JINGLE_IBB):
            transport = JingleTransportIBB()
        else:
            logger.error('No suitable transport method available for %s',
                         contact.jid)
            return None

        senders = 'initiator'
        if request:
            senders = 'responder'
        transfer = JingleFileTransfer(jingle,
                                      transport=transport,
                                      file_props=file_props,
                                      senders=senders)
        jingle.add_content('file' + helpers.get_random_string(), transfer)
        jingle.start_session()
        return transfer.transport.sid

    @staticmethod
    def __hash_support(contact: types.ResourceContact) -> str | None:
        if contact.supports(Namespace.HASHES_2):
            if contact.supports(Namespace.HASHES_BLAKE2B_512):
                return 'blake2b-512'
            if contact.supports(Namespace.HASHES_BLAKE2B_256):
                return 'blake2b-256'
            if contact.supports(Namespace.HASHES_SHA3_512):
                return 'sha3-512'
            if contact.supports(Namespace.HASHES_SHA3_256):
                return 'sha3-256'
            if contact.supports(Namespace.HASHES_SHA512):
                return 'sha-512'
            if contact.supports(Namespace.HASHES_SHA256):
                return 'sha-256'
        return None

    def get_jingle_sessions(self,
                            *,
                            jid: str | None = None,
                            sid: str | None = None,
                            media: str | None = None
                            ) -> list[JingleSession]:
        if jid is None and sid is None and media is None:
            raise ValueError(f'Invalid get_jingle_sessions({jid=}, {sid=}, {media=}) call')

        return [
            s
            for s in self._sessions.values()
            if (
                    (jid is None or s.peerjid == jid)
                    and (sid is None or s.sid == sid)
                    and (media is None or s.get_content(media))
            )
        ]

    def set_file_info(self, file_: dict[str, Any]) -> None:
        # Saves information about the files we have transferred
        # in case they need to be requested again.
        self._files.append(file_)

    def get_file_info(self,
                      peerjid: str,
                      hash_: str | None = None,
                      name: str | None = None,
                      _account: str | None = None
                      ) -> dict[str, Any] | None:
        if hash_:
            for file in self._files:  # DEBUG
                # if f['hash'] == '1294809248109223':
                if file['hash'] == hash_ and file['peerjid'] == peerjid:
                    return file
        elif name:
            for file in self._files:
                if file['name'] == name and file['peerjid'] == peerjid:
                    return file
        return None

    def get_jingle_session(self,
                           *,
                           sid: str,
                           ) -> JingleSession | None:
        if sid is not None:
            return self._sessions.get(sid)
        else:
            raise ValueError(f'Invalid get_jingle_session({sid=}) call')

    def find_jingle_session(self,
                            *,
                            jid: JID,
                            kind: JingleSessionKind,
                            media: set[str],
                            ) -> JingleSession | None:
        assert jid.is_bare

        best, n_best = None, -1
        for session in self._sessions.values():
            if (
                session.kind == kind
                and JID(session.peerjid).new_as_bare() == jid
                and (n_matching := len(media & session.get_media())) > n_best
            ):
                best, n_best = session, n_matching

        return best
