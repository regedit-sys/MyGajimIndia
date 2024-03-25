from collections import defaultdict
import unittest
from inspect import iscoroutinefunction

import nbxmpp

from gajim.common.jingle_bells import adhoc_async
from gajim.common.jingle_bells.jingle_av_session import JingleAVSession
from gajim.common.jingle_bells.client_adapter import ClientAdapter


def create_test_session_pair():
    romeo_session = JingleAVSession(MockBridgedClientAdapter, )
    juliet_session = JingleAVSession(MockBridgedClientAdapter)
    
    romeo_session.stream.other = juliet_session.stream
    juliet_session.stream.other = romeo_session.stream
    return romeo_session, juliet_session


class MockBridgedClientAdapter(ClientAdapter):
    """
    Binds one session to another, all send_stanzas from one will go to the other
    """
    def __init__(self, session):
        self.other = None
        self.iq_futures = {}
        self.iq_counter = 0
        self.q = adhoc_async.Queue()
        self.mock_outgoing = []
        self.mock_incoming = []
        self.mock_raised_events = []
        self.session = session
        self._raised_events=set()
        self.raise_event=unittest.mock.MagicMock(side_effect=self._raise_event)
        self.handlers=defaultdict(list)
        
    def make_iq(self, payload):
        iq = nbxmpp.Iq(typ="set", to=self.session.peer_jid)
        iq.addChild(node=payload)
        iq['from']=nbxmpp.JID.from_string('romeo@montague.example/orchard')
        # self.send_stanza(iq)
        return iq

    async def read_stanza(self):
        stanza = await self.q.get()
        self.mock_incoming.append(stanza)
        return stanza

    def send_stanza(self, stanza):
        res = self.iq_counter
        stanza['id']=str(res)
        stanza['from']='mock@mock.ge'
        self.iq_counter+=1
        self.mock_outgoing.append(stanza)
        self.other.on_stanza(stanza)

    def send_iq(self, stanza):
        stanza = self.make_iq(stanza)
        self.send_stanza(stanza)

    def on_stanza(self, stanza):
        if stanza.name == 'iq' and stanza['type'] in ('result', 'type'):
            if stanza['id'] in self.iq_futures:
                self.iq_futures[stanza['id']].set_result(stanza)
        else:
            
            self.q.put_nowait(stanza)

    def _fire(self, ev_cls, args,kwargs):
        for h in self.handlers.get(ev_cls.name,()):
            ev=ev_cls('mock-account', self.session, *args,**kwargs)
            h(ev)

    def _raise_event(self, ev, *args,**kwargs):
        self.mock_raised_events.append(ev('mock-account', self.session, *args, **kwargs))
        self._fire(ev,args,kwargs)
        
    async def get_ice_servers(self):
        return []


class AdhocAsyncTestCase(unittest.TestCase):
    def _callTestMethod(self, method):
        if iscoroutinefunction(method):
            adhoc_async.run(method())
            
        else:
            method()

    def _callSetUp(self):
        if iscoroutinefunction(self.setUp):
            adhoc_async.run(self.setUp())
        else:
            self.setUp()

    def _callTearDown(self):
        if iscoroutinefunction(self.tearDown):
            adhoc_async.run(self.tearDown())
        else:
            self.tearDown()


def helper_list_gst_pipe_elements(pipe):
    res= []
    iter_ = pipe.iterate_elements()
    while (e := iter_.next().elem):
        res.append(e)
    return res


def mock_app_settings_get(val):
    return {'audio_input_device': "audiotestsrc wave=pink-noise",
            'video_input_device': 'videotestsrc pattern=ball',
            'audio_input_volume': 90,
            'audio_output_volume': 90,
            'audio_output_device': 'autoaudiosink',
            'video_see_self': True}[val]
