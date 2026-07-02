import time
import os
import re

log_file = r'C:\Users\AmitSinghMAQSoftware\.gemini\antigravity\brain\975990a8-7ff8-4adb-877e-eb70c2fe0c66\.system_generated\tasks\task-3142.log'

while True:
    if os.path.exists(log_file):
        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                content = f.read()
                match = re.search(r'\"temp_path\":\s*\"([^\"]+\.pptx)\"', content)
                if match:
                    print('FOUND_PPTX:', match.group(1))
                    break
        except Exception:
            pass
    time.sleep(5)
