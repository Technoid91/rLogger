import threading
from web import app, push_packet
from sniffer import cleanup_loop, process_packet, set_push_packet, init_db, log, INTERFACE
from scapy.all import sniff


def run_web():
    app.run(host='0.0.0.0', port=5001, debug=False, threaded=True)


def run_sniffer():
    bpf_filter = "arp or (udp and (port 67 or port 68 or port 5353))"
    sniff(iface=INTERFACE, filter=bpf_filter, prn=process_packet, store=False)


if __name__ == '__main__':
    init_db()
    set_push_packet(push_packet)

    log.info("Запуск rLogger")

    threading.Thread(target=cleanup_loop, daemon=True).start()
    threading.Thread(target=run_web, daemon=True).start()

    log.info("Веб: http://0.0.0.0:5001")
    log.info("Сниффер: %s", INTERFACE)

    run_sniffer()