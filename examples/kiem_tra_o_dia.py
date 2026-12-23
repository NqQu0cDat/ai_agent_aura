"""Tác vụ mẫu loại "command": không gọi Claude, chỉ in ra khi có điều cần báo."""
import argparse
import shutil

parser = argparse.ArgumentParser()
parser.add_argument("--canh-bao-duoi-gb", type=float, default=15)
args = parser.parse_args()

free_gb = shutil.disk_usage("/").free / 1e9
if free_gb < args.canh_bao_duoi_gb:
    print(f"Ổ đĩa chỉ còn trống {free_gb:.1f} GB.")
