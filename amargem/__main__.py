import logging
import signal
import sys


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="a-margem: %(levelname)s: %(message)s")
    try:
        from .app import Application
    except (ImportError, ValueError) as error:
        print(
            f"O À Margem precisa do GTK 4 e do Libadwaita com PyGObject: {error}", file=sys.stderr
        )
        return 1
    application = Application()
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    return application.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
