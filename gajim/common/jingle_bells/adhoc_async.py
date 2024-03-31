import collections
import inspect
import traceback
import weakref

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib


class CancelledError(Exception):
    pass


tasks = weakref.WeakSet()


class MyFuture:
    def __init__(self):
        self.val = None
        self.is_set = False
        self.callbacks = []
        self.exception = None
        self.is_future = True

    def add_done_callback(self, cb):
        if self.is_set:
            cb(self)
        else:
            self.callbacks.append(cb)

    def done(self):
        return self.is_set

    def set_result(self, val=None):
        self.val = val
        self.is_set = True
        self.fire_callbacks()

    def set_exception(self, e: Exception):
        self.exception = e
        self.is_set = True
        if not self.callbacks:
            if not isinstance(e, CancelledError):
                raise e  # not awaited anywhere apparently
        self.fire_callbacks()

    def fire_callbacks(self):
        for cb in self.callbacks:
            GLib.idle_add(self._cb_wrapper, cb)
        self.callbacks = []

    def _cb_wrapper(self, cb):
        cb(self)

        return False

    def __await__(self):
        if not self.is_set:
            yield self
        if self.exception:
            raise self.exception
        return self.val

    def cancel(self):
        self.set_exception(CancelledError())
        self.fire_callbacks()


class MyTask(MyFuture):
    _current_task = None
    all_tasks = weakref.WeakSet()

    def __init__(self, coro, callbacks=None):
        super().__init__()
        assert inspect.iscoroutine(coro)
        self.coro = coro
        self.callbacks = callbacks or []
        global _tasks
        # _tasks.append(self)
        GLib.idle_add(self.step, None)
        self.is_running = True
        self.must_cancel = False
        self.all_tasks.add(self)
        self._fut_waiter = None

    def __repr__(self):
        return f'<MyTask for {self.coro}>'

    def cancel(self):

        if self.is_running:
            if self._fut_waiter:
                self._fut_waiter.set_exception(CancelledError())
            self.must_cancel = True

    def step(self, f):
        self._fut_waiter = None
        exc = None
        if self.must_cancel:
            exc = CancelledError()
            self.must_cancel = False
        try:
            MyTask._current_task = self
            if exc:
                result = self.coro.throw(exc)
            else:
                result = self.coro.send(None)
        except StopIteration as e:
            self.is_running = False
            self.set_result(e.value)
        except CancelledError:
            self.is_running = False
            super().cancel()
        except Exception as e:
            self.is_running = False
            self.set_exception(e)
        else:
            if result is None:
                # Bare yield relinquishes control for one event loop iteration.
                GLib.idle_add(self.step, None)
            if getattr(result, "is_future", False):
                self._fut_waiter = result
                result.callbacks.append(self.step)


async def gather(*args):
    children = []
    n_to_wait = 0
    n_done = 0
    outer = MyFuture()

    def done_callback(f):
        nonlocal n_done
        n_done += 1
        if n_done == n_to_wait:
            outer.set_result([c.val for c in children])

    futures = []
    for future_or_coro in args:
        if not hasattr(future_or_coro, "is_future"):
            future = MyTask(future_or_coro)
        else:
            future = future_or_coro
        if not future.is_set:
            n_to_wait += 1

        future.callbacks.append(done_callback)
        futures.append(future)
        children.append(future)

    if n_to_wait == 0:
        return [c.val for c in children]
    return await outer

FIRST_COMPLETED = 0
FIRST_EXCEPTION = 1
ALL_COMPLETED = 2


async def wait(tasks, return_when=ALL_COMPLETED):
    """Like `asyncio.wait` with `return_when=ALL_COMPLETED (default)`"""
    children = []
    counter = len(tasks)
    outer = MyFuture()
    done = set()
    pending = set()

    def done_callback(f):
        nonlocal counter
        counter -= 1
        if (counter <= 0 or
                return_when == FIRST_COMPLETED or
                return_when == FIRST_EXCEPTION and (f.exception is not None)):
            outer.set_result(None)

    futures = []
    for future_or_coro in tasks:
        if not hasattr(future_or_coro, "is_future"):
            future = MyTask(future_or_coro)
        else:
            future = future_or_coro
        futures.append(future)
    for f in futures:
        f.add_done_callback(done_callback)
    await outer
    for f in futures:
        if f.is_set:
            done.add(f)
        else:
            pending.add(f)
    return done, pending


async def nap(time):
    f = MyFuture()
    tid = GLib.timeout_add(time, f.set_result, None)
    try:
        await f
    except CancelledError:
        if not f.is_set:
            GLib.source_remove(tid)
        raise


async def tick():
    f = MyFuture()
    tid = GLib.idle_add(f.set_result, None)
    try:
        await f
    except CancelledError:
        GLib.source_remove(tid)
        raise


class MultiError(Exception):
    """Raised when multiple exceptions have been raised in tasks running in parallel.
    Python3.11 adds https://docs.python.org/3/library/exceptions.html#ExceptionGroup
    but gajim targets Python3.10 so far
    """

    def __init__(self, exceptions) -> None:
        super().__init__(exceptions)

        self.msg = ''
        for i, exc in enumerate(exceptions, 1):
            if i > 1:
                self.msg += '\n\n'

            self.msg += 'Details of embedded exception {}:\n\n  {}: {}'.format(
                i, exc.__class__.__name__, exc)

    @property
    def exceptions(self):
        return self.args[0]

    def __str__(self):
        return ', '.join(''.join(traceback.format_exception(exc)) for exc in self.args[0])

    def __repr__(self) -> str:
        return '<{}: {}>'.format(self.__class__.__name__,
                                 ', '.join(repr(exc) for exc in self.args[0]))

    def is_one(self, exception_class):
        non_cancelled_exceptions = [e for e in self.exceptions if not isinstance(e, CancelledError)]
        return len(non_cancelled_exceptions) == 1 and isinstance(non_cancelled_exceptions[0], exception_class)


class TimeoutContextManager:
    def __init__(self, timeout):
        self.timeout = timeout
        self._host_task = None
        self._cancelled = False

    def on_cancel(self, ):
        self._cancelled = True
        self._host_task._fut_waiter.cancel()

    async def __aenter__(self):
        self._host_task = MyTask._current_task
        self.tid = GLib.timeout_add(self.timeout, self.on_cancel)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if not self._cancelled:
            GLib.source_remove(self.tid)
        return not exc_val or exc_type == CancelledError


class MyNursery:
    """
    Take a look at https://github.com/agronholm/aionursery/
    They also create a MultiError exception which they raise in __aexit__,
    and then that has to be caught instead of CancelledError
    """

    def __init__(self):
        self._tasks = set()
        # self._tasks=WeakSet()
        self._host_task = None

    def start_soon(self, func, *args, **kwargs):
        task = MyTask(func, callbacks=[self._on_finished])
        self._tasks.add(task)
        task.nursery = self
        # task.callbacks.append(self._on_finished)
        return task

    def _on_finished(self, f: MyTask):
        if f.exception and not isinstance(f.exception, CancelledError):
            for t in self._tasks:
                t.cancel()
            if self._host_task:
                self._host_task.cancel()
        else:
            self._tasks.discard(f)

    async def __aenter__(self):
        self._host_task = MyTask._current_task
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """
        _on_finished raises CancelledError and cancels myself
        we suppress CancelledError -> the host task cannot be cancelled from the outside
        we raise CancelledError -> it overrides the actual errors
        """
        exceptions = []
        if exc_val is not None:
            # The host task raised an exception or was cancelled externally
            self.cancel()
            if isinstance(exc_val, GeneratorExit):
                return  # if coroutine is being freed before exiting
            if exc_type is not CancelledError:
                exceptions.append(exc_val)

        while self._tasks:
            try:
                done, _pending = await wait(self._tasks, return_when=FIRST_EXCEPTION)

                for task in done:
                    self._tasks.discard(task)
                    if task.exception and not isinstance(task.exception, CancelledError):
                        exceptions.append(task.exception)
            except CancelledError as e:
                # We may be cancelled because
                # outside - someone called host.cancel - just raise that
                # inside - some task errored out - get its error
                self.cancel()
                child_exceptions = [task.exception for task in self._tasks if
                                    task.exception and not isinstance(task.exception, CancelledError)]
                if child_exceptions:
                    raise MultiError(child_exceptions)
                else:
                    raise
        if exceptions:
            raise MultiError(exceptions)

    def cancel(self):
        for task in self._tasks:
            task.cancel()


class Event:
    """Asynchronous equivalent to threading.Event.

    Class implementing event objects. An event manages a flag that can be set
    to true with the set() method and reset to false with the clear() method.
    The wait() method blocks until the flag is true. The flag is initially
    false.
    """

    def __init__(self):
        self._waiters = collections.deque()
        self._value = False

    def __repr__(self):
        res = super().__repr__()
        extra = "set" if self._value else "unset"
        if self._waiters:
            extra = f"{extra}, waiters:{len(self._waiters)}"
        return f"<{res[1:-1]} [{extra}]>"

    def is_set(self):
        """Return True if and only if the internal flag is true."""
        return self._value

    def set(self):
        """Set the internal flag to true. All coroutines waiting for it to
        become true are awakened. Coroutine that call wait() once the flag is
        true will not block at all.
        """
        if not self._value:
            self._value = True

            for fut in self._waiters:
                if not fut.done():
                    fut.set_result(True)

    def clear(self):
        """Reset the internal flag to false. Subsequently, coroutines calling
        wait() will block until set() is called to set the internal flag
        to true again."""
        self._value = False

class QueueEmpty(Exception):
    pass


class QueueFull(Exception):
    pass


class Queue:
    """A queue, useful for coordinating producer and consumer coroutines.
    FIXME: when put_nowait is called right before queue desrtuction, we get RuntimeError
    """

    def __init__(self, maxsize=0):
        self._maxsize = maxsize
        # Futures.
        self._getters = collections.deque()
        # Futures.
        self._putters = collections.deque()
        self._unfinished_tasks = 0
        self._finished = Event()
        self._finished.set()
        self._init(maxsize)

    def _init(self, maxsize):
        self._queue = collections.deque()

    def _get(self):
        return self._queue.popleft()

    def _put(self, item):
        self._queue.append(item)


    def _wakeup_next(self, waiters):
        # Wake up the next waiter (if any) that isn't cancelled.
        while waiters:
            waiter = waiters.popleft()
            if not waiter.done():
                waiter.set_result(None)
                break

    def __repr__(self):
        return f"<{type(self).__name__} at {id(self):#x} {self._format()}>"

    def __str__(self):
        return f"<{type(self).__name__} {self._format()}>"

    def _format(self):
        result = f"maxsize={self._maxsize!r}"
        if getattr(self, "_queue", None):
            result += f" _queue={list(self._queue)!r}"
        if self._getters:
            result += f" _getters[{len(self._getters)}]"
        if self._putters:
            result += f" _putters[{len(self._putters)}]"
        if self._unfinished_tasks:
            result += f" tasks={self._unfinished_tasks}"
        return result

    def qsize(self):
        """Number of items in the queue."""
        return len(self._queue)

    def empty(self):
        """Return True if the queue is empty, False otherwise."""
        return not self._queue

    def full(self):
        """Return True if there are maxsize items in the queue.

        Note: if the Queue was initialized with maxsize=0 (the default),
        then full() is never True.
        """
        if self._maxsize <= 0:
            return False
        else:
            return self.qsize() >= self._maxsize

    def put_nowait(self, item):
        """Put an item into the queue without blocking.

        If no free slot is immediately available, raise QueueFull.
        """
        if self.full():
            raise QueueFull
        self._put(item)
        self._unfinished_tasks += 1
        self._finished.clear()
        self._wakeup_next(self._getters)

    async def get(self):
        """Remove and return an item from the queue.

        If queue is empty, wait until an item is available.
        """
        while self.empty():
            getter = MyFuture()
            self._getters.append(getter)
            try:
                await getter
            except:
                getter.cancel()  # Just in case getter is not done yet.
                try:
                    # Clean self._getters from canceled getters.
                    self._getters.remove(getter)
                except ValueError:
                    # The getter could be removed from self._getters by a
                    # previous put_nowait call.
                    pass
                if not self.empty() and not getter.is_set:
                    # We were woken up by put_nowait(), but can't take
                    # the call.  Wake up the next in line.
                    self._wakeup_next(self._getters)
                raise
        return self.get_nowait()

    def get_nowait(self):
        """Remove and return an item from the queue.

        Return an item if one is immediately available, else raise QueueEmpty.
        """
        if self.empty():
            raise QueueEmpty
        item = self._get()
        self._wakeup_next(self._putters)
        return item


def run(coro):
    exception = None
    val = None
    loop = GLib.MainLoop()

    def on_done(t):
        loop.quit()
        nonlocal exception
        exception = t.exception
        nonlocal val
        val = t.val

    MyTask(coro, [on_done])
    loop.run()
    if exception is not None:
        print(traceback.print_tb(exception.__traceback__))
        raise exception
    return val


def wrap_glib(source_object, method, *args,**kwargs):
    """wraps glib functions using AsyncResult, like vala,
    so you can just await the result instead of supplying a callback"""
    f = MyFuture()
    def cb(source_object, g_async_result):
        try:
            f.set_result(getattr(source_object, f"{method}_finish")(g_async_result))
        except Exception as e:
            f.set_exception(e)
    getattr(source_object, f"{method}_async")(
        *args,**kwargs,
        callback=cb
    )
    return f

