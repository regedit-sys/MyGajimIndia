import gc
import unittest
import weakref
from inspect import iscoroutinefunction

from gajim.common.jingle_bells import adhoc_async
from test.common.jingle_bells.helper import AdhocAsyncTestCase


class TaskCancellationTestCase(AdhocAsyncTestCase):
    cancellation_handler_called = False

    async def _test_subj(self):
        await adhoc_async.tick()

    async def test_task_is_cleaned_up_upon_cancellation(self):
        t = adhoc_async.MyTask(self._test_subj())
        t.cancel()
        wr = weakref.ref(t)
        del t
        await adhoc_async.tick()
        gc.collect()
        self.assertIsNone(wr())

    async def _long_test_subj(self):
        try:
            await adhoc_async.nap(10000)
        except adhoc_async.CancelledError:
            self.cancellation_handler_called = True

    async def test_task_cancellation_handler_called(self):
        t = adhoc_async.MyTask(self._long_test_subj())
        await adhoc_async.tick()
        t.cancel()
        await adhoc_async.tick()
        self.assertTrue(self.cancellation_handler_called)


class CancelTest(AdhocAsyncTestCase):
    long_good_completed = False

    async def long_good(self):
        try:
            await adhoc_async.nap(100)
        except adhoc_async.CancelledError:
            self.long_good_cancelled = True
            raise
        self.long_good_completed = True

    async def test_cancel_task(self):
        self.long_good_cancelled = False
        t = adhoc_async.MyTask(self.long_good())
        await adhoc_async.nap(10)
        t.cancel()
        await adhoc_async.tick()
        self.assertTrue(self.long_good_cancelled)
        self.assertFalse(self.long_good_completed)


class NurseryBadTaskTest(AdhocAsyncTestCase):
    def setUp(self):
        self._log = []

    async def long_good(self):
        await adhoc_async.nap(100)
        self.long_good_run = True
        return "long good result"

    async def bad(self):
        await adhoc_async.tick()
        raise ValueError

    async def test(self):
        with self.assertRaises(adhoc_async.MultiError):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.long_good())
                n.start_soon(self.bad())


class NurseryCancellationHandlerInHostTest(AdhocAsyncTestCase):
    long_good_run = False

    def setUp(self):
        self._log = []

    async def long_good(self):
        try:
            await adhoc_async.nap(100)
        except adhoc_async.CancelledError:
            self._log.append("nursery child cancelled")
            raise
        self.long_good_run = True
        return "long good result"

    async def nursery_host(self):
        try:
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.long_good())
        except adhoc_async.CancelledError:
            self._log.append("nursery host cancellation handler called")
            raise

    async def test(self):
        t = adhoc_async.MyTask(self.nursery_host())
        self._log.append("nursery host started")
        await adhoc_async.nap(10)
        self._log.append("cancelling nursery host")
        t.cancel()
        self._log.append("cancelled nursery host")
        await adhoc_async.tick()
        await adhoc_async.tick()
        wr = weakref.ref(t)
        del t
        gc.collect()
        self.assertFalse(wr(), "task must be cleaned up")
        self.assertEqual(
            len(adhoc_async.MyTask.all_tasks), 1, "no extra tasks must run"
        )
        self.assertFalse(self.long_good_run)
        self.assertSequenceEqual(
            self._log,
            [
                "nursery host started",
                "cancelling nursery host",
                "cancelled nursery host",
                "nursery host cancellation handler called",
                "nursery child cancelled",
            ],
        )


class NurseryTest(AdhocAsyncTestCase):
    long_good_run = False
    short_good_run = False

    async def test_raise_caught(self):
        """A task inside the nursery raises an exception and it's caught by the host"""
        try:
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.short_good())
                n.start_soon(self.long_good())
                n.start_soon(self.bad())
        except adhoc_async.MultiError as e:
            if e.is_one(ZeroDivisionError):
                self.assertFalse(
                    e.is_one(ValueError), "must not be some other exception"
                )
                self.assertFalse(self.long_good_run)
                self.assertTrue(self.short_good_run)
                return
        self.fail("shouldn't be reached")

    async def test_raise_cancelled_error(self):
        try:
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.cancelled_task())
                n.start_soon(self.short_good())
                n.start_soon(self.long_good())
        except adhoc_async.CancelledError:
            self.fail("CancelledError must not be raised when child raises it")

        self.assertTrue(
            self.long_good_run,
            "Child task being cancelled must not cancel other child tasks, unlike an exception",
        )
        self.assertTrue(self.short_good_run, "This shouldn't even be possible")

    async def _test_cancel_host_host(self):
        async with adhoc_async.MyNursery() as n:
            n.start_soon(self.short_good())
            n.start_soon(self.long_good())
        pass

    async def test_cancel_host(self):
        """If a host is cancelled, so should all its children"""
        host = adhoc_async.MyTask(self._test_cancel_host_host())

        await adhoc_async.nap(30)
        host.cancel()
        self.assertTrue(self.short_good_run)
        self.assertFalse(self.long_good_run)
        wr = weakref.ref(host)
        del host
        await adhoc_async.tick()
        # second tick because nursery on_finished .-> add_callback -> idle_add
        await adhoc_async.tick()
        gc.collect()
        self.assertEqual(
            len(adhoc_async.MyTask.all_tasks),
            1,
            'only this task must keep running. the "host" and its children must die',
        )

    async def cancelled_task(self):
        await adhoc_async.nap(10)
        raise adhoc_async.CancelledError

    async def short_good(self):

        await adhoc_async.nap(10)
        self.short_good_run = True
        return "short good result"

    async def long_good(self):
        await adhoc_async.nap(100)
        self.long_good_run = True
        return "long good result"

    async def bad(self):
        await adhoc_async.nap(20)
        self.bad_run = 1 / 0
        await adhoc_async.nap(10)
        self.bad_run = True

    async def bad_immediate(self):
        self.bad_run = 1 / 0
        await adhoc_async.nap(10)

    async def test_child_fail(self):
        self.short_good_run = False
        self.long_good_run = False
        self.bad_run = False
        with self.assertRaises(adhoc_async.MultiError):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.long_good())
                n.start_soon(self.short_good())
                n.start_soon(self.bad())
    
        self.assertTrue(self.short_good_run)
        self.assertFalse(self.long_good_run)
        self.assertFalse(self.bad_run)

    async def nested_nursery(self):
        async with adhoc_async.MyNursery() as n:
            n.start_soon(self.bad())
            await adhoc_async.nap(5)

        self.fail("must not be reached")

    async def test_nested_nursery_bad_child(self):
        with self.assertRaises(adhoc_async.MultiError):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.nested_nursery())
                await adhoc_async.MyFuture()

    async def test_bad_nursery(self):
        with self.assertRaises(adhoc_async.MultiError) as ctx:
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.bad())
                # 1/0
        self.assertIsInstance(ctx.exception.exceptions[0], ZeroDivisionError)

    async def immediate(self):
        return "immediate result"

    async def test_nursery(self):
        self.short_good_run = False
        self.cancellation_handler_called = False
        async with adhoc_async.MyNursery() as n:
            n.start_soon(self.short_good())
        self.assertTrue(self.short_good_run)

    async def test_nursery_fail(self):
        self.short_good_run = False
        self.cancellation_handler_called = False
        with self.assertRaises(adhoc_async.MultiError):
            async with adhoc_async.MyNursery() as n:
                n.start_soon(self.bad())
                n.start_soon(self.short_good())
        self.assertTrue(self.short_good_run)

    async def test_wait_default_all_completed(self):
        done, pending = await adhoc_async.wait(
            [self.short_good(), self.long_good(), self.bad()]
        )
        self.assertFalse(pending)
        self.assertSetEqual(
            set([(f.is_set, str(f.val), str(f.exception)) for f in done]),
            {
                (True, "short good result", "None"),
                (True, "long good result", "None"),
                (True, "None", "division by zero"),
            },
        )

    async def test_wait_default_first_completed(self):
        done, pending = await adhoc_async.wait(
            [self.short_good(), self.long_good(), self.bad()],
            adhoc_async.FIRST_COMPLETED,
        )
        self.assertSetEqual(
            set(
                [
                    (
                        f.is_set,
                        str(f.val),
                        str(f.exception),
                        str(f.coro.__qualname__),
                    )
                    for f in done
                ]
            ),
            {(True, "short good result", "None", "NurseryTest.short_good")},
        )
        self.assertSetEqual(
            set(
                [
                    (
                        f.is_set,
                        str(f.val),
                        str(f.exception),
                        str(f.coro.__qualname__),
                    )
                    for f in pending
                ]
            ),
            {
                (False, "None", "None", "NurseryTest.bad"),
                (False, "None", "None", "NurseryTest.long_good"),
            },
        )

    async def test_wait_first_exception(self):
        done, pending = await adhoc_async.wait(
            [self.short_good(), self.immediate(), self.long_good(), self.bad()],
            adhoc_async.FIRST_EXCEPTION,
        )
        self.assertSetEqual(
            {(f.is_set, str(f.val), str(f.exception)) for f in done},
            {
                (True, "None", "division by zero"),
                (True, "short good result", "None"),
                (True, "immediate result", "None"),
            },
        )
        self.assertSetEqual(
            {(f.is_set, str(f.val), str(f.exception)) for f in pending},
            {(False, "None", "None")},
        )

    async def test_wait_first_exception_bad_immediate(self):
        done, pending = await adhoc_async.wait(
            [
                self.short_good(),
                self.immediate(),
                self.long_good(),
                self.bad_immediate(),
            ],
            adhoc_async.FIRST_EXCEPTION,
        )
        self.assertSetEqual(
            {(f.is_set, str(f.val), str(f.exception)) for f in done},
            {
                (True, "None", "division by zero"),
                (True, "immediate result", "None"),
            },
        )
        self.assertListEqual(
            [(f.is_set, str(f.val), str(f.exception)) for f in pending],
            [
                (False, "None", "None"),
                (False, "None", "None"),
            ],
        )

    async def test_timeout_enough_time(self):
        async with adhoc_async.TimeoutContextManager(2000):
            await adhoc_async.nap(10)
            return
        self.fail("must not be reached")
        await adhoc_async.nap(1)

    async def test_timeout_not_enough_time(self):
        async with adhoc_async.TimeoutContextManager(200):
            await adhoc_async.nap(200)
            self.fail("must not be reached")
