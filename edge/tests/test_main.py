import signal
import subprocess
import sys
import time

from gsnl.models.outbox import Outbox

CONFIG = """
chu_ky_giay = 5
""" + "".join(
    f'[[cong]]\nten = "c{n}"\nduong_dan = "/dev/khong-co-{n}"\n[[cong.dong_ho]]\nma = "m{n}"\ndia_chi = 1\nloai = "at-mpm-i10"\n'
    for n in range(8)
)


def test_first_start_with_many_ports_does_not_fight_over_the_new_file(tmp_path):
    (tmp_path / "dong-ho.toml").write_text(CONFIG, "utf-8")
    env = {"GSNL_CONFIG_DIR": str(tmp_path), "GSNL_DATA_DIR": str(tmp_path), "PYTHONPATH": "."}
    process = subprocess.Popen([sys.executable, "-m", "gsnl.main"], env=env, stdout=subprocess.PIPE, text=True)
    time.sleep(2)
    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=20)
    assert process.returncode == 0 and "Traceback" not in output, output
    state = Outbox(tmp_path / "hang-cho.db").state()
    assert all("không có cổng này" in state[f"error:m{n}"] for n in range(8))
