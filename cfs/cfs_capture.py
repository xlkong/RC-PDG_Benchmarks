#!/usr/bin/env python3
"""Run core-cpu1 and capture the TO_LAB UDP telemetry stream (port 2234).

After init:
  1. send TO_LAB EnableOutput (MID 0x1880, fc 6, dest 127.0.0.1) via
     CI_LAB uplink UDP 1234 so TO_LAB starts forwarding;
  2. every 8.3 s send HK_SEND_COMBINED_PKT (MID 0x189c, payload =
     HK_COMBINED_PKT1_MID LE) so hk downlinks its combined packet.

Writes trace.jsonl: one JSON record per observed CCSDS packet, plus
marker records for injected commands.
Usage: python3 cfs_capture.py [duration_s]  (default 90)
"""
import socket, subprocess, time, json, sys, signal, threading, os

DUR = int(sys.argv[1]) if len(sys.argv) > 1 else 90
RUN_DIR = os.environ.get(
    'CFS_RUN_DIR',
    '/home/xysec/workspace/cfs_runtime_src/build-native_std/exe/cpu1')
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, 'trace.jsonl')

subprocess.run(['pkill', '-f', 'core-cpu1'],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(1)

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.bind(('0.0.0.0', 2234))
sock.settimeout(0.5)

def build_cmd(mid, fc, payload):
    total = 8 + len(payload)
    msg = bytearray(total)
    msg[0] = (mid >> 8) & 0xFF
    msg[1] = mid & 0xFF
    msg[2] = 0xC0
    msg[3] = 0x00
    msg[4:6] = (total - 7).to_bytes(2, 'big')
    msg[6] = fc
    msg[8:total] = payload
    chk = 0
    for i, b in enumerate(msg):
        if i != 7:
            chk ^= b
    msg[7] = chk
    return bytes(msg)

proc = subprocess.Popen(['./core-cpu1'], cwd=RUN_DIR,
                        stdout=open(os.path.join(HERE, 'cfs_console.log'), 'w'),
                        stderr=subprocess.STDOUT)

print('waiting for cFS init...')
time.sleep(25)
uplink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
uplink.sendto(build_cmd(0x1880, 6, b'127.0.0.1'.ljust(16, b'\x00')),
              ('127.0.0.1', 1234))
print('EnableOutput sent')
# TO_LAB does not subscribe to HK_COMBINED_PKT1 by default; add it.
# TO_LAB_AddPacket_Payload_t = {uint32 Stream, CFE_SB_Qos_t Flags
#   (uint8+uint8), uint8 BufLimit, pad} -> 8B payload, 16B total
msg = bytearray(16)
msg[0] = 0x18
msg[1] = 0x80
msg[2] = 0xC0
msg[4:6] = (16 - 7).to_bytes(2, 'big')
msg[6] = 0x02                 # TO_LAB_ADD_PKT_CC
msg[8:12] = (0x089c).to_bytes(4, 'little')   # Stream = HK_COMBINED_PKT1_MID
msg[14] = 4                                # BufLimit
chk = 0
for i, b in enumerate(msg):
    if i != 7:
        chk ^= b
msg[7] = chk
uplink.sendto(bytes(msg), ('127.0.0.1', 1234))
print('AddPkt(HK_COMBINED_PKT1) sent')
time.sleep(2)

t0 = time.time()
send_times = []

def combined_sender():
    # HK_SendCombinedPktCmd_t: primary hdr (6B) + cmd sec hdr (2B) +
    # CFE_SB_MsgId_t OutMsgToSend (4B) -> 12B total, no padding
    msg = bytearray(12)
    msg[0] = 0x18
    msg[1] = 0x9c
    msg[2] = 0xC0
    msg[3] = 0x00
    msg[4:6] = (12 - 7).to_bytes(2, 'big')
    msg[6] = 0x00
    msg[8:12] = (0x089c).to_bytes(4, 'little')
    chk = 0
    for i, b in enumerate(msg):
        if i != 7:
            chk ^= b
    msg[7] = chk
    while time.time() - t0 < DUR - 3:
        uplink.sendto(bytes(msg), ('127.0.0.1', 1234))
        send_times.append(time.time() - t0)
        time.sleep(8.3)

th = threading.Thread(target=combined_sender)
th.start()

n = 0
mids = {}
with open(OUT, 'w') as f:
    while time.time() - t0 < DUR:
        try:
            data, addr = sock.recvfrom(4096)
        except socket.timeout:
            continue
        ts = time.time() - t0
        if len(data) < 6:
            continue
        mid = (data[0] << 8) | data[1]
        seq = ((data[2] << 8) | data[3]) & 0x3FFF
        rec = {'t': round(ts, 4), 'mid': '0x%04x' % mid, 'seq': seq,
               'len': len(data), 'payload': data.hex()}
        f.write(json.dumps(rec) + '\n')
        n += 1
        mids[rec['mid']] = mids.get(rec['mid'], 0) + 1

th.join(timeout=5)
proc.send_signal(signal.SIGINT)
time.sleep(2)
if proc.poll() is None:
    proc.kill()

json.dump(send_times, open(os.path.join(HERE, 'send_times.json'), 'w'))
print('captured_packets:', n)
print('elapsed_s: %.1f' % (time.time() - t0))
print('mids:', json.dumps(mids, indent=1))
