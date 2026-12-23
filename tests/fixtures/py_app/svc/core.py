import os


class Base:
    def boot(self):
        pass


class Engine(Base):
    def start(self):
        self.boot()
        self.step()

    def step(self):
        self.start()


def helper():
    os.path.join("a")
