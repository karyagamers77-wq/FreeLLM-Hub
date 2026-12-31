import sys

from hub.__main__ import main

sys.exit(main(["chat", *sys.argv[1:]]))
