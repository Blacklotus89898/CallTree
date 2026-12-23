import { fmt } from "@/lib/util";
import * as U from "./lib/util";

const start = () => {
  fmt();
  U.fmt();
  new Server().listen(3000);
};

class Server {
  listen(p: number) {
    this.log();
  }
  log() {}
}

start();
