"""gsnl-rescan: forget the meters found so far. The installer's command restarts the service around this."""

import sys

from gsnl.config import OUTBOX_FILE
from gsnl.models.outbox import Outbox


def main() -> int:
    if OUTBOX_FILE.exists():
        outbox = Outbox(OUTBOX_FILE)
        outbox.forget_ports(keep=set())
        outbox.close()
    print("Đã quên các đồng hồ cũ, đang dò lại từ đầu. Xem: sudo gsnl-status")
    return 0


if __name__ == "__main__":
    sys.exit(main())
