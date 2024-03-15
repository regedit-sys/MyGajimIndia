# This file is part of Gajim.
#
# Gajim is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published
# by the Free Software Foundation; version 3 only.
#
# Gajim is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with Gajim. If not, see <http://www.gnu.org/licenses/>.

from __future__ import annotations

import sys
import enum
import inspect
import logging
import operator
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from typing import TypeVar
from typing import TYPE_CHECKING

try:
    # 3.11+
    from enum import global_enum
except ImportError:
    # Remove when 3.11+
    def global_enum(cls):
        sys.modules[cls.__module__].__dict__.update(cls.__members__)
        return cls

from nbxmpp import NodeProcessed

from gajim.common import app
from gajim.common.events import ApplicationEvent


log = logging.getLogger('gajim.c.ged')


@global_enum
class EventPriority(enum.IntEnum):
    PRECORE = 10
    CORE = 20
    POSTCORE = 30
    PREGUI = 40
    PREGUI1 = 50
    GUI1 = 60
    POSTGUI1 = 70
    PREGUI2 = 80
    GUI2 = 90
    POSTGUI2 = 100
    POSTGUI = 110


if TYPE_CHECKING:
    PRECORE = EventPriority.PRECORE
    CORE = EventPriority.CORE
    POSTCORE = EventPriority.POSTCORE
    PREGUI = EventPriority.PREGUI
    PREGUI1 = EventPriority.PREGUI1
    GUI1 = EventPriority.GUI1
    POSTGUI1 = EventPriority.POSTGUI1
    PREGUI2 = EventPriority.PREGUI2
    GUI2 = EventPriority.GUI2
    POSTGUI2 = EventPriority.POSTGUI2
    POSTGUI = EventPriority.POSTGUI


ApplicationEventT = TypeVar('ApplicationEventT', bound=ApplicationEvent)
HandlerFuncT = Callable[[ApplicationEventT], None]
EventHandlerT = tuple[str, EventPriority, HandlerFuncT]


class EventProcessed(Exception):
    """
    Raised by event handlers to stop further handling of the event.
    Unlike `nbxmpp.NodeProcessed`, this exception is not propagated
    outside `raise_event()`.
    """
    pass


@dataclass(eq=True, frozen=True, slots=True)
class EventHandler:
    event: str
    priority: EventPriority
    handler: HandlerFuncT


class GlobalEventsDispatcher:
    handlers: dict[str, list[EventHandler]]

    def __init__(self):
        self.handlers = {}

    def _register_event_handler(self, handler: EventHandler) -> None:
        if handler.event not in self.handlers:
            self.handlers[handler.event] = [handler]
            return

        handlers_list = self.handlers[handler.event]
        if handler in handlers_list:
            # Don’t register same handler/prio multiple times
            return

        handlers_list.append(handler)
        handlers_list.sort(key=lambda e: e.priority)

    def register_event_handler(self,
                               event_name: str,
                               priority: EventPriority,
                               handler: HandlerFuncT) -> None:

        entry = EventHandler(event_name, priority, handler)
        self._register_event_handler(entry)

    def _remove_event_handler(self, handler: EventHandler) -> None:
        try:
            self.handlers[handler.event].remove(handler)
        except (KeyError, ValueError):
            log.warning('%s was never registered', handler)

    def remove_event_handler(self,
                             event_name: str,
                             priority: EventPriority,
                             handler: HandlerFuncT) -> None:

        entry = EventHandler(event_name, priority, handler)
        self._remove_event_handler(entry)

    @staticmethod
    def _log_event(event_obj: ApplicationEvent,
                   fmt, *args, **kwargs):
        log.debug(
            '[<%s at %#x>] ' + fmt,
            event_obj.name, id(event_obj), *args, **kwargs
        )

    @staticmethod
    def _log_event_handler(event_obj: ApplicationEvent,
                           handler: HandlerFuncT,
                           fmt, *args, **kwargs):
        if inspect.ismethod(handler):
            GlobalEventsDispatcher._log_event(
                event_obj, 'calling %s(self=%s, event=...)' + fmt,
                handler.__func__.__qualname__, handler.__self__, *args, **kwargs
            )
        else:
            GlobalEventsDispatcher._log_event(
                event_obj, 'calling %s(event=...)' + fmt,
                handler.__qualname__, *args, **kwargs
            )

    def raise_event(self, event_obj: ApplicationEvent) -> None:
        def ev_log(fmt, *args, **kwargs):
            GlobalEventsDispatcher._log_event(
                event_obj, fmt, *args, **kwargs)

        ev_log("raised %s", event_obj)
        event_name = event_obj.name
        if event_name in self.handlers:
            node_processed = False
            # Iterate over a copy of the handler list, so that the original list
            # can be modified while iterating
            for entry in self.handlers[event_name].copy():
                handler = entry.handler

                def ev_log_handler(fmt='', *args, **kwargs):
                    GlobalEventsDispatcher._log_event_handler(
                        event_obj, handler, fmt, *args, **kwargs)

                try:
                    ev_log_handler()
                    handler(event_obj)
                except NodeProcessed:
                    ev_log_handler(' -> NodeProcessed')
                    node_processed = True
                except EventProcessed:
                    ev_log_handler(' -> EventProcessed')
                    break
                except Exception as e:
                    ev_log_handler(' raised %s', e)
                    log.error('Error while running %s: %s', entry, e)
                    traceback.print_exc()
            if node_processed:
                ev_log('done, re-raising NodeProcessed')
                raise NodeProcessed
            ev_log('done')


class EventHelper:
    __event_handlers: list[EventHandler]

    def __init__(self):
        self.__event_handlers = []

    def has_events_registered(self) -> bool:
        return bool(self.__event_handlers)

    def register_event(self,
                       event_name: str,
                       priority: EventPriority,
                       handler: HandlerFuncT) -> None:

        entry = EventHandler(event_name, priority, handler)
        if entry in self.__event_handlers:
            return

        self.__event_handlers.append(entry)
        app.ged._register_event_handler(entry)

    def register_events(self, events: list[EventHandlerT]) -> None:
        for e in events:
            entry = EventHandler(*e)
            if entry in self.__event_handlers:
                continue

            self.__event_handlers.append(entry)
            app.ged._register_event_handler(entry)

    def unregister_event(self,
                         event_name: str,
                         priority: EventPriority,
                         handler: HandlerFuncT) -> None:

        entry = EventHandler(event_name, priority, handler)
        try:
            self.__event_handlers.remove(entry)
            app.ged._remove_event_handler(entry)
        except ValueError:
            log.warning('%s was never registered', entry)

    def unregister_events(self) -> None:
        for handler in self.__event_handlers:
            app.ged._remove_event_handler(handler)
        self.__event_handlers.clear()
