import urllib.parse

import nbxmpp

from gajim.common import app
from gajim.common.jingle_bells import adhoc_async



class ClientAdapter:
    @classmethod
    def prepare(cls, gajim_client, module):
        return lambda session: cls(gajim_client, module, session)

    def __init__(self, gajim_client, module, session):
        self.gajim_client = gajim_client
        self.module = module
        self.session = session
        self._iq_futures = {}
        self.iq_counter = 0
        self.q = adhoc_async.Queue()

    async def read_stanza(self):
        stanza = await self.q.get()
        return stanza

    def send_iq(self, payload):
        id_ = self.gajim_client.connection.send_stanza(self.make_iq(payload))
        # self.module.watch_iq_response(str(self.session.peer_jid), id_, self)
        # self._iq_futures[id_] = adhoc_async.MyFuture()
        # res = await self._iq_futures[id_]
        # del self._iq_futures[id_]
        # if res['type'] != 'result':
        #     raise self.session.PeerError(res)
        # return res

    def make_iq(self, payload):
        iq = nbxmpp.Iq(typ="set", to=self.session.peer_jid)
        iq.addChild(node=payload)
        # self.send_stanza(iq)
        return iq

    def on_stanza(self, stanza):
        if stanza.name == "iq" and stanza["type"] in ("result", "error"):
            if stanza["id"] in self._iq_futures:
                self._iq_futures[stanza["id"]].set_result(stanza)
            return
        self.q.put_nowait(stanza)

    def send_stanza(self, stanza):
        self.gajim_client.connection.send_stanza(stanza)

    def ack(self, stanza, error_msg=""):
        response: nbxmpp.Node = stanza.buildReply(
            "error" if error_msg else "result"
        )
        response.kids = []
        if error_msg:
            response.addChild(node=nbxmpp.Node("reason"))
        self.send_stanza(response)

    async def get_ice_servers(self):
        stanza = nbxmpp.Iq(
            typ="get",
            to=self.gajim_client.connection.domain,
        )
        stanza.addChild("services", namespace="urn:xmpp:extdisco:2")
        f = adhoc_async.MyFuture()
        self.gajim_client.connection.SendAndCallForResponse(
            stanza, lambda c, resp: f.set_result(resp)
        )
        res = [
            ice_server_uri_from_node(service_node)
            for service_node in (await f).getTag("services").iterTags("service")
        ]
        return res

    def raise_event(self, event, *args, **kwargs):
        app.ged.raise_event(
            event(self.gajim_client.account, self.session, *args, **kwargs)
        )


def _e(value):
        return urllib.parse.quote(value, safe="")


def ice_server_uri_from_node(node: nbxmpp.Node):

    res = [node["type"], "://"]
    if node["username"] and node["password"]:
        res += [_e(node["username"]), ":", _e(node["password"]), "@"]
    res += _e(node["host"])
    if node["port"]:
        res += [":", _e(node["port"])]
    if node["transport"]:
        res += ["?transport=", _e(node["transport"])]
    return "".join(res)
