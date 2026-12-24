import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "."))
import schedule
from schedule import Scheduler


def job():
    pass


s = Scheduler()
assert s.clear() == 0
s.every().hour.do(job).tag("a")
s.every().hour.do(job).tag("a", "b")
s.every().hour.do(job)
assert s.clear("missing") == 0 and len(s.jobs) == 3
assert s.clear("a") == 2 and len(s.jobs) == 1
assert s.clear() == 1 and s.jobs == []

schedule.every().hour.do(job).tag("x")
schedule.every().hour.do(job)
assert schedule.clear("x") == 1
assert schedule.clear() == 1
