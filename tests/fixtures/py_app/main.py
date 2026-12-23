from svc.core import Engine, helper
import svc.core as core


def run():
    e = Engine()
    e.start()
    helper()
    core.helper()


if __name__ == "__main__":
    run()
