"""Check one host name for `brainrc audit-facts`: exit 0 if it resolves, 1 if DNS says there is no
such name, 3 if it can't tell (no network, a timeout). Reads only."""
import socket
import sys

try:
    socket.getaddrinfo(sys.argv[1], 443)
except socket.gaierror as e:
    sys.exit(1 if e.errno in (getattr(socket, "EAI_NONAME", None), getattr(socket, "EAI_NODATA", None)) else 3)
