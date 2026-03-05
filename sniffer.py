import sys
import logging
import threading
import time
from threading import Lock
from scapy.all import sniff, ARP, DHCP, DNS, UDP, Ether
from database import get_db, init_db, upsert_device, update_session, log_packet, close_stale_sessions, purge_old_packets

INTERFACE = sys.argv[1] if len(sys.argv) > 1 else "eth0"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
log = logging.getLogger(__name__)

db_lock = Lock()
_push_packet = None


def set_push_packet(fn):
    global _push_packet
    _push_packet = fn


def process_mac(mac: str, hostname: str = None, pkt_type: str = '', service: str = None):
    if not mac or mac in ('ff:ff:ff:ff:ff:ff', '00:00:00:00:00:00'):
        return

    with db_lock:
        with get_db() as conn:
            upsert_device(conn, mac, hostname)
            update_session(conn, mac)
            log_packet(conn, mac, pkt_type, service)

    if _push_packet:
        from datetime import datetime
        _push_packet({
            'time':     datetime.now().strftime('%H:%M:%S'),
            'type':     pkt_type,
            'mac':      mac,
            'hostname': hostname or '',
            'service':  service or '',
        })


def handle_arp(pkt):
    arp = pkt[ARP]
    if arp.hwsrc and arp.hwsrc != '00:00:00:00:00:00':
        process_mac(arp.hwsrc, pkt_type='ARP')


def handle_dhcp(pkt):
    mac = pkt[Ether].src
    hostname = None
    for opt in pkt[DHCP].options:
        if isinstance(opt, tuple) and opt[0] == 'hostname':
            hostname = opt[1].decode('utf-8', errors='ignore') if isinstance(opt[1], bytes) else str(opt[1])
            break
    if mac and mac != 'ff:ff:ff:ff:ff:ff':
        process_mac(mac, hostname=hostname, pkt_type='DHCP')
        if hostname:
            log.info("DHCP  %s  %s", mac, hostname)


def handle_mdns(pkt):
    mac = pkt[Ether].src
    if not mac or mac in ('ff:ff:ff:ff:ff:ff', '01:00:5e:00:00:fb'):
        return
    service = None
    try:
        dns = pkt[DNS]
        if dns.qd:
            name = dns.qd.qname.decode('utf-8', errors='ignore').rstrip('.')
            if name:
                service = name
    except Exception:
        pass
    process_mac(mac, pkt_type='mDNS', service=service)


def process_packet(pkt):
    try:
        if pkt.haslayer(ARP):
            handle_arp(pkt)
        elif pkt.haslayer(DHCP):
            handle_dhcp(pkt)
        elif pkt.haslayer(UDP) and pkt.haslayer(DNS):
            handle_mdns(pkt)
    except Exception:
        pass


def cleanup_loop():
    while True:
        time.sleep(300)
        close_stale_sessions()
        purge_old_packets()
        log.info("Очистка выполнена")