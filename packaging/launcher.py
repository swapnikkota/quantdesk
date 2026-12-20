"""Entry point for the packaged desktop app."""
import multiprocessing
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from quantdesk.ui.app import main

    sys.exit(main())
