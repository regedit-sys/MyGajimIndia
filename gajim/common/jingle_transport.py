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


# Handles Jingle Transports (currently only ICE-UDP)


from __future__ import annotations

from typing import Any
from typing import Callable
from typing import TypeAlias

import enum
import logging
import socket
import uuid
from enum import Enum
from enum import IntEnum
from enum import unique

import nbxmpp
from nbxmpp.namespaces import Namespace
from nbxmpp.util import generate_id

try:
    from gi.repository import Farstream
except ImportError:
    pass

from gajim.common import app
from gajim.common.client import Client
from gajim.common.file_props import FileProp
from gajim.common.jingle_content import JingleContent
from gajim.common.helpers import TlsFingerprint
from gajim.common.helpers import TlsFingerprintHash

log = logging.getLogger('gajim.c.jingle_transport')

# we need this because JingleTransport impls have different __init__() signature than the base class
JingleTransportDerived: TypeAlias = 'JingleTransportIBB|JingleTransportICEUDP|JingleTransportSocks5'

transports: dict[str, Callable[[nbxmpp.Node], type[JingleTransportDerived]]] = {}


def get_jingle_transport(node: nbxmpp.Node) -> type[JingleTransportDerived]:
    namespace = node.getNamespace()
    if namespace in transports:
        return transports[namespace](node)


@unique
class TransportType(IntEnum):
    '''
    Possible types of a JingleTransport
    '''
    ICEUDP = 1
    SOCKS5 = 2
    IBB = 3


@unique
class JingleTlsRole(Enum):
    '''
    Possible values for the setup attribute of a fingerprint element
    '''
    ActPass = enum.auto()
    Active = enum.auto()
    Passive = enum.auto()


_JINGLE_TLS_ROLE = [
    ("active", JingleTlsRole.Active),
    ("actpass", JingleTlsRole.ActPass),
    ("passive", JingleTlsRole.Passive),
]
JINGLE_TLS_ROLE_FROM_STR = { k: v for k, v in _JINGLE_TLS_ROLE }
JINGLE_TLS_ROLE_TO_STR = { v: k for k, v in _JINGLE_TLS_ROLE }

_JINGLE_TLS_HASH = [
    ("sha-256", TlsFingerprintHash.SHA256),
]
JINGLE_TLS_HASH_FROM_STR = { k: v for k, v in _JINGLE_TLS_HASH }
JINGLE_TLS_HASH_TO_STR = { v: k for k, v in _JINGLE_TLS_HASH }


class JingleTlsFingerprint(TlsFingerprint):
    role: JingleTlsRole

    def __init__(self, fpr: bytes, hash: TlsFingerprintHash, role: JingleTlsRole):
        super().__init__(fpr=fpr, hash=hash)
        self.role = role

    def __str__(self):
        return ' '.join((
            f'a=fingerprint:{self.get_hash()} {self.get_hex()}',
            f'a=setup:{self.get_role()}',
        ))

    def get_hash(self) -> str:
        return JINGLE_TLS_HASH_TO_STR[self.hash]

    def get_role(self) -> str:
        return JINGLE_TLS_ROLE_TO_STR[self.role]

    @classmethod
    def from_fingerprint(cls, fpr: str, hash: str, role: str) -> JingleTlsFingerprint:
        return cls(
            fpr=TlsFingerprint._parse_hex(fpr),
            hash=JINGLE_TLS_HASH_FROM_STR[hash],
            role=JINGLE_TLS_ROLE_FROM_STR[role],
        )

    @classmethod
    def from_obj(cls, obj: TlsFingerprint, role: JingleTlsRole) -> JingleTlsFingerprint:
        # TODO: this is kind of dirty
        #       find a way to construct JingleTlsFingerprint directly from TlsCredentials
        return cls(
            fpr=obj.fpr,
            hash=obj.hash,
            role=role,
        )


class JingleTransport:
    '''
    An abstraction of a transport in Jingle sessions
    '''

    __slots__ = ['type_', 'candidates', 'remote_candidates', 'connection',
                 'file_props', 'ourjid', 'sid', 'all_remote_candidates']

    type_: TransportType
    candidates: list[dict[str, Any]]
    remote_candidates: list[Any]
    all_remote_candidates: list[Any]

    connection: Client | None
    file_props: FileProp | None
    ourjid: str | None
    sid: str | None

    def __init__(self, type_: TransportType) -> None:
        self.type_ = type_
        self.candidates = []
        self.remote_candidates = []
        self.all_remote_candidates = []

        self.connection = None
        self.file_props = None
        self.ourjid = None
        self.sid = None

    def make_candidate(self, candidate: dict[str, Any]) -> Any:
        '''
        Build a candidate stanza for the given candidate
        '''

    def make_transport(self,
                       candidates: list[dict[str, Any]] | None = None
                       ) -> nbxmpp.Node:
        '''
        Build a transport stanza with the given candidates (or self.candidates
        if candidates is None)
        '''
        payload = []

        payload.extend(
            self.make_candidate(c)
            for c
            in (candidates if candidates is not None else self.candidates)
        )

        transport = nbxmpp.Node('transport', payload=payload)
        return transport

    def parse_transport_stanza(self, transport: nbxmpp.Node):
        '''
        Return the list of transport candidates from a transport stanza
        '''

    def set_connection(self, conn: Client) -> None:
        self.connection = conn
        if not self.sid:
            self.sid = generate_id()

    def set_file_props(self, file_props: FileProp) -> None:
        self.file_props = file_props

    def set_our_jid(self, jid: str) -> None:
        self.ourjid = jid

    def set_sid(self, sid: str) -> None:
        self.sid = sid


class JingleTransportSocks5(JingleTransport):
    '''
    Socks5 transport in jingle scenario
    Note: Don't forget to call set_file_props after initialization
    '''

    remote_candidates: list[dict[str, Any]]

    def __init__(self, node: nbxmpp.Node | None = None) -> None:
        JingleTransport.__init__(self, TransportType.SOCKS5)

        if node and node.getAttr('sid'):
            self.sid = node.getAttr('sid')

    def make_candidate(self, candidate) -> nbxmpp.Node:
        log.info('candidate dict, %s', candidate)
        attrs = {
            'cid': candidate['candidate_id'],
            'host': candidate['host'],
            'jid': candidate['jid'],
            'port': candidate['port'],
            'priority': candidate['priority'],
            'type': candidate['type']
        }

        return nbxmpp.Node('candidate', attrs=attrs)

    def make_transport(self,
                       candidates: list[dict[str, Any]] | None = None,
                       ) -> nbxmpp.Node:
        if candidates is None:
            self._add_local_ips_as_candidates()
            self._add_additional_candidates()
            self._add_proxy_candidates()
            transport = JingleTransport.make_transport(self, self.candidates)
        else:
            transport = nbxmpp.Node('transport')
        transport.setNamespace(Namespace.JINGLE_BYTESTREAM)
        transport.setAttr('sid', self.sid)
        if self.file_props.dstaddr:
            transport.setAttr('dstaddr', self.file_props.dstaddr)
        return transport

    def parse_transport_stanza(self,
                               transport: nbxmpp.Node
                               ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for candidate in transport.iterTags('candidate'):
            cand = {
                'state': 0,
                'target': self.ourjid,
                'host': candidate['host'],
                'port': int(candidate['port'] or 1080),
                'candidate_id': candidate['cid'],
                'type': candidate['type'] or 'direct',
                'priority': candidate['priority']
            }
            candidates.append(cand)

            # we need this when we construct file_props on session-initiation
        if candidates:
            self.remote_candidates = candidates
        return candidates

    def _add_candidates(self, candidates: list[dict[str, Any]]) -> None:
        for cand in candidates:
            in_remote = False
            for cand2 in self.remote_candidates:
                if (cand['host'] == cand2['host'] and
                        cand['port'] == cand2['port']):
                    in_remote = True
                    break
            if not in_remote:
                self.candidates.append(cand)

    def _add_local_ips_as_candidates(self) -> None:
        if not app.settings.get_account_setting(self.connection.name,
                                                'ft_send_local_ips'):
            return
        if not self.connection:
            return
        port = int(app.settings.get('file_transfers_port'))
        # type preference of connection type. XEP-0260 section 2.2
        type_preference = 126
        priority = (2**16) * type_preference

        hosts: set[str | None] = set()
        local_ip_cand: list[dict[str, Any]] = []

        my_ip = self.connection.local_address
        if my_ip is None:
            log.warning('No local address available')

        else:
            candidate = {
                'host': my_ip,
                'candidate_id': generate_id(),
                'port': port,
                'type': 'direct',
                'jid': self.ourjid,
                'priority': priority
            }
            hosts.add(my_ip)
            local_ip_cand.append(candidate)

        try:
            for addrinfo in socket.getaddrinfo(socket.gethostname(), None):
                addr = addrinfo[4][0]
                if (addr not in hosts and not addr.startswith('127.') and
                        addr != '::1'):
                    candidate = {
                        'host': addr,
                        'candidate_id': generate_id(),
                        'port': port,
                        'type': 'direct',
                        'jid': self.ourjid,
                        'priority': priority,
                        'initiator': self.file_props.sender,
                        'target': self.file_props.receiver
                    }
                    hosts.add(addr)
                    local_ip_cand.append(candidate)
        except socket.gaierror:
            pass  # ignore address-related errors for getaddrinfo

        try:
            from netifaces import AF_INET
            from netifaces import AF_INET6
            from netifaces import ifaddresses
            from netifaces import interfaces
            for ifaceName in interfaces():
                addresses = ifaddresses(ifaceName)
                if AF_INET in addresses:
                    for address in addresses[AF_INET]:
                        addr = address['addr']
                        if addr in hosts or addr.startswith('127.'):
                            continue
                        candidate = {
                            'host': addr,
                            'candidate_id': generate_id(),
                            'port': port,
                            'type': 'direct',
                            'jid': self.ourjid,
                            'priority': priority,
                            'initiator': self.file_props.sender,
                            'target': self.file_props.receiver
                        }
                        hosts.add(addr)
                        local_ip_cand.append(candidate)
                if AF_INET6 in addresses:
                    for address in addresses[AF_INET6]:
                        addr = address['addr']
                        if (addr in hosts or addr.startswith('::1') or
                                addr.count(':') != 7):
                            continue
                        candidate = {
                            'host': addr,
                            'candidate_id': generate_id(),
                            'port': port,
                            'type': 'direct',
                            'jid': self.ourjid,
                            'priority': priority,
                            'initiator': self.file_props.sender,
                            'target': self.file_props.receiver
                        }
                        hosts.add(addr)
                        local_ip_cand.append(candidate)

        except ImportError:
            pass

        self._add_candidates(local_ip_cand)

    def _add_additional_candidates(self) -> None:
        if not self.connection:
            return
        type_preference = 126
        priority = (2**16) * type_preference
        additional_ip_cand = []
        port = int(app.settings.get('file_transfers_port'))
        ft_add_hosts = app.settings.get('ft_add_hosts_to_send')

        if ft_add_hosts:
            hosts = [e.strip() for e in ft_add_hosts.split(',')]
            for host in hosts:
                candidate = {
                    'host': host,
                    'candidate_id': generate_id(),
                    'port': port,
                    'type': 'direct',
                    'jid': self.ourjid,
                    'priority': priority,
                    'initiator': self.file_props.sender,
                    'target': self.file_props.receiver
                }
                additional_ip_cand.append(candidate)

        self._add_candidates(additional_ip_cand)

    def _add_proxy_candidates(self) -> None:
        if not self.connection:
            return
        type_preference = 10
        priority = (2**16) * type_preference
        proxy_cand = []
        socks5conn = self.connection
        proxyhosts = socks5conn.get_module(
            'Bytestream')._get_file_transfer_proxies_from_config(
                self.file_props)

        if proxyhosts:
            self.file_props.proxyhosts = proxyhosts

            for proxyhost in proxyhosts:
                candidate = {
                    'host': proxyhost['host'],
                    'candidate_id': generate_id(),
                    'port': int(proxyhost['port']),
                    'type': 'proxy',
                    'jid': proxyhost['jid'],
                    'priority': priority,
                    'initiator': self.file_props.sender,
                    'target': self.file_props.receiver
                }
                proxy_cand.append(candidate)

        self._add_candidates(proxy_cand)

    def get_content(self) -> JingleContent | None:
        sesn = self.connection.get_module('Jingle').get_jingle_session(
            sid=self.file_props.sid)
        for content in sesn.contents.values():
            if content.transport == self:
                return content
        return None

    def _on_proxy_auth_ok(self, proxy):
        log.info('proxy auth ok for %s', str(proxy))
        # send activate request to proxy, send activated confirmation to peer
        if not self.connection:
            return
        sesn = self.connection.get_module('Jingle').get_jingle_session(
            sid=self.file_props.sid)
        if sesn is None:
            return

        iq = nbxmpp.Iq(to=proxy['jid'], frm=self.ourjid, typ='set')
        auth_id = 'au_' + proxy['sid']
        iq.setID(auth_id)
        query = iq.setTag('query', namespace=Namespace.BYTESTREAM)
        query.setAttr('sid', proxy['sid'])
        activate = query.setTag('activate')
        activate.setData(sesn.peerjid)
        iq.setID(auth_id)
        self.connection.connection.send(iq)

        content = nbxmpp.Node('content')
        content.setAttr('creator', 'initiator')
        content_object = self.get_content()
        content.setAttr('name', content_object.name)
        transport = nbxmpp.Node('transport')
        transport.setNamespace(Namespace.JINGLE_BYTESTREAM)
        transport.setAttr('sid', proxy['sid'])
        activated = nbxmpp.Node('activated')
        cid = None

        if 'cid' in proxy:
            cid = proxy['cid']
        else:
            for host in self.candidates:
                if (host['host'] == proxy['host'] and
                        host['jid'] == proxy['jid'] and
                        host['port'] == proxy['port']):
                    cid = host['candidate_id']
                    break
        if cid is None:
            raise Exception('cid is missing')
        activated.setAttr('cid', cid)
        transport.addChild(node=activated)
        content.addChild(node=transport)
        sesn.send_transport_info(content)


class JingleTransportIBB(JingleTransport):
    block_sz: str

    def __init__(self,
                 node: nbxmpp.Node | None = None,
                 block_sz: str | None = None
                 ) -> None:

        JingleTransport.__init__(self, TransportType.IBB)

        if block_sz:
            self.block_sz = block_sz
        else:
            self.block_sz = '4096'

        if node and node.getAttr('sid'):
            self.sid = node.getAttr('sid')

    def make_transport(self,
                       candidates: list[dict[str, Any]] | None = None
                       ) -> nbxmpp.Node:
        transport = nbxmpp.Node('transport')
        transport.setNamespace(Namespace.JINGLE_IBB)
        transport.setAttr('block-size', self.block_sz)
        transport.setAttr('sid', self.sid)
        return transport


class JingleTransportICEUDP(JingleTransport):
    __slots__ = ['our_fingerprint', 'peer_fingerprint']

    our_fingerprint: JingleTlsFingerprint | None
    peer_fingerprint: JingleTlsFingerprint | None

    def __init__(self, node: nbxmpp.Node | None) -> None:
        JingleTransport.__init__(self, TransportType.ICEUDP)
        self.our_fingerprint = None
        self.peer_fingerprint = None

    def make_candidate(self, candidate) -> nbxmpp.Node:
        types = {
            Farstream.CandidateType.HOST: 'host',
            Farstream.CandidateType.SRFLX: 'srflx',
            Farstream.CandidateType.PRFLX: 'prflx',
            Farstream.CandidateType.RELAY: 'relay',
            Farstream.CandidateType.MULTICAST: 'multicast'
        }
        attrs: dict[str, Any] = {
            'component': candidate.component_id,
            'foundation': '1',  # hack
            'generation': '0',
            'ip': candidate.ip,
            'network': '0',
            'port': candidate.port,
            'priority': int(candidate.priority),  # hack
            'id': str(uuid.uuid4())
        }
        if candidate.type in types:
            attrs['type'] = types[candidate.type]
        if candidate.proto == Farstream.NetworkProtocol.UDP:
            attrs['protocol'] = 'udp'
        else:
            # we actually don't handle properly different tcp options in jingle
            attrs['protocol'] = 'tcp'
        return nbxmpp.Node('candidate', attrs=attrs)

    def make_transport(self,
                       candidates: list[dict[str, Any]] | None = None
                       ) -> nbxmpp.Node:
        transport = JingleTransport.make_transport(self, candidates)
        transport.setNamespace(Namespace.JINGLE_ICE_UDP)

        # NOTE: assume that if candidates is [], we are sending an error stanza.
        #       Otherwise, we are sending something, either a full transport or
        #       a transport-info, and thus send the fingerprint just to be sure.
        #       Consequently, `candidates != []` is not the same as `candidates`
        #       here!
        if self.our_fingerprint and candidates != []:
            print(f"XXX: transport({id(self):#x}): sending our fingerprint: {self.our_fingerprint}")
            fingerprint = nbxmpp.Node(
                tag='fingerprint',
                attrs={
                    'hash': self.our_fingerprint.get_hash(),
                    'setup': self.our_fingerprint.get_role(),
                },
                payload=self.our_fingerprint.get_hex(),
            )
            fingerprint.setNamespace(Namespace.JINGLE_DTLS)
            transport.addChild(node=fingerprint)
        elif candidates != []:
            print(f"XXX: transport({id(self):#x}): not sending our fingerprint")
        else:
            print(f"XXX: transport({id(self):#x}): sending empty transport")

        if self.candidates and self.candidates[0].username and \
                self.candidates[0].password:
            transport.setAttr('ufrag', self.candidates[0].username)
            transport.setAttr('pwd', self.candidates[0].password)
        return transport

    def parse_transport_stanza(self, transport: nbxmpp.Node):
        fingerprint = transport.getTag('fingerprint', namespace=Namespace.JINGLE_DTLS)
        if fingerprint:
            # FIXME do not accept a new fingerprint if we have one, instead verify that they match
            if self.peer_fingerprint:
                log.warning(f"DTLS peer fingerprint received twice")

            self.peer_fingerprint = JingleTlsFingerprint.from_fingerprint(
                fpr=fingerprint.getData(),
                hash=fingerprint.getAttr('hash'),
                role=fingerprint.getAttr('setup'),
            )
            print(f"XXX: transport({id(self):#x}): got peer fingerprint: {self.peer_fingerprint}")
        elif not self.peer_fingerprint:
            print(f"XXX: transport({id(self):#x}): did not get peer fingerprint")

        for candidate in transport.iterTags('candidate'):
            foundation = str(candidate['foundation'])
            component_id = int(candidate['component'])
            ip = str(candidate['ip'])
            port = int(candidate['port'])
            base_ip = None
            base_port = 0
            if candidate['protocol'] == 'udp':
                proto = Farstream.NetworkProtocol.UDP
            else:
                # we actually don't handle properly different tcp options in
                # jingle
                proto = Farstream.NetworkProtocol.TCP
            priority = int(candidate['priority'])
            types = {
                'host': Farstream.CandidateType.HOST,
                'srflx': Farstream.CandidateType.SRFLX,
                'prflx': Farstream.CandidateType.PRFLX,
                'relay': Farstream.CandidateType.RELAY,
                'multicast': Farstream.CandidateType.MULTICAST
            }
            if 'type' in candidate and candidate['type'] in types:
                type_ = types[candidate['type']]
            else:
                log.warning('Unknown type %s', candidate['type'])
                type_ = Farstream.CandidateType.HOST
            username = str(transport['ufrag'])
            password = str(transport['pwd'])
            ttl = 0

            cand = Farstream.Candidate.new_full(foundation, component_id, ip,
                                                port, base_ip, base_port,
                                                proto, priority, type_,
                                                username, password, ttl)

            self.remote_candidates.append(cand)
            self.all_remote_candidates.append(cand)


transports[Namespace.JINGLE_ICE_UDP] = lambda _: JingleTransportICEUDP
transports[Namespace.JINGLE_BYTESTREAM] = lambda _: JingleTransportSocks5
transports[Namespace.JINGLE_IBB] = lambda _: JingleTransportIBB
