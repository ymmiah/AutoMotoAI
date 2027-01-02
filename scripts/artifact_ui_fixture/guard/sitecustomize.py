"""Test fixture only: no outbound network except the exact loopback fixture."""
import os
import socket
from pathlib import Path

port=int(os.environ.get("FIXTURE_PORT","0"))
log=Path(os.environ["FIXTURE_NETWORK_LOG"])
_original_connect=socket.socket.connect
_original_connect_ex=socket.socket.connect_ex
_original_getaddrinfo=socket.getaddrinfo
def _allowed(address):
    return isinstance(address,tuple) and address[0] in ("127.0.0.1","::1") and address[1]==port
def _blocked(address):
    local=isinstance(address,tuple) and address[0] in ("127.0.0.1","::1","localhost")
    with log.open("a",encoding="utf-8") as f:f.write(("local" if local else "external")+" blocked\n")
    raise OSError("Fixture network denied")
def connect(sock,address):
    return _original_connect(sock,address) if _allowed(address) else _blocked(address)
def connect_ex(sock,address):
    return _original_connect_ex(sock,address) if _allowed(address) else _blocked(address)
def getaddrinfo(host,port_arg,*args,**kwargs):
    if host in ("127.0.0.1","::1","localhost") and str(port_arg)==str(port):
        return _original_getaddrinfo(host,port_arg,*args,**kwargs)
    return _blocked((host,port_arg))
socket.socket.connect=connect
socket.socket.connect_ex=connect_ex
socket.getaddrinfo=getaddrinfo
socket.gethostbyname=lambda host: _blocked((host,0))
socket.gethostbyname_ex=lambda host: _blocked((host,0))
