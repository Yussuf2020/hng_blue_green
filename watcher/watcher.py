# watcher/watcher.py  (full file in repo)
import os
import time
import re
import json
import requests
from collections import deque
from datetime import datetime

LOG_PATH = os.getenv('NGINX_LOG_PATH', '/var/log/nginx/access.log')
SLACK_WEBHOOK = os.getenv('SLACK_WEBHOOK_URL')
ERROR_RATE_THRESHOLD = float(os.getenv('ERROR_RATE_THRESHOLD', '2'))
WINDOW_SIZE = int(os.getenv('WINDOW_SIZE', '200'))
ALERT_COOLDOWN = int(os.getenv('ALERT_COOLDOWN_SEC', '300'))
MAINTENANCE_MODE = os.getenv('MAINTENANCE_MODE', 'false').lower() == 'true'
ACTIVE_POOL = os.getenv('ACTIVE_POOL', 'blue')

# simple regex tokens: pool=blue release=... upstream_status=200 upstream=127.0.0.1:3000 request_time=0.001 upstream_response_time=0.001
token_re = re.compile(r'(\S+)=(".*?"|\S+)')

def post_slack(text, attachments=None):
    if not SLACK_WEBHOOK:
        print("No SLACK_WEBHOOK_URL set; skipping Slack post.")
        return
    payload = {"text": text}
    try:
        requests.post(SLACK_WEBHOOK, json=payload, timeout=5)
    except Exception as e:
        print("Slack post failed:", e)

def tail_file(path):
    with open(path, 'r') as f:
        # go to end
        f.seek(0,2)
        while True:
            line = f.readline()
            if not line:
                time.sleep(0.1)
                continue
            yield line

def parse_line(line):
    # extract tokens like pool=blue release=rid upstream_status=502 upstream=127.0.0.1:3000 request_time=0.12
    data = {}
    for m in token_re.finditer(line):
        k = m.group(1)
        v = m.group(2).strip('"')
        data[k] = v
    # also extract status (first numeric after request)
    status_match = re.search(r'"\S+ \S+ \S+"\s+(\d{3})', line)
    if status_match:
        data['status'] = status_match.group(1)
    return data

def main():
    window = deque(maxlen=WINDOW_SIZE)
    last_seen_pool = ACTIVE_POOL
    last_alert_at = {'failover': 0, 'error_rate': 0}

    for line in tail_file(LOG_PATH):
        if MAINTENANCE_MODE:
            continue
        parsed = parse_line(line)
        status = int(parsed.get('status') or 0)
        is_5xx = 500 <= status <= 599
        window.append(1 if is_5xx else 0)

        # error rate check
        if len(window) >= 10:  # wait for some samples
            rate = (sum(window) / len(window)) * 100
            if rate > ERROR_RATE_THRESHOLD:
                now = time.time()
                if now - last_alert_at['error_rate'] > ALERT_COOLDOWN:
                    msg = f":warning: High 5xx rate detected: {rate:.2f}% over last {len(window)} requests"
                    post_slack(msg)
                    print(f"[{datetime.utcnow().isoformat()}] ALERT sent: error_rate {rate:.2f}%")
                    last_alert_at['error_rate'] = now

        # failover detection
        pool_token = parsed.get('pool') or parsed.get('pool=') or parsed.get('X-App-Pool') or parsed.get('pool')
        reported_pool = None
        # tokens stored as 'pool' or 'pool=blue' depending; try keys
        for k in parsed:
            if k.lower().startswith('pool'):
                reported_pool = parsed[k]
                break
        if reported_pool and reported_pool != last_seen_pool:
            now = time.time()
            if now - last_alert_at['failover'] > ALERT_COOLDOWN:
                msg = f":rotating_light: Failover detected: {last_seen_pool} -> {reported_pool}"
                post_slack(msg)
                print(f"[{datetime.utcnow().isoformat()}] ALERT sent: failover {last_seen_pool}->{reported_pool}")
                last_alert_at['failover'] = now
            last_seen_pool = reported_pool

if __name__ == '__main__':
    main()
