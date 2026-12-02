import argparse
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = PROJECT_ROOT / "data" / "external" / "online_retail.xlsx"
DATASET_URL = "https://archive.ics.uci.edu/static/public/352/online+retail.zip"


def download_dataset(output_path=DEFAULT_OUTPUT, force=False):
    output_path = Path(output_path)
    if output_path.exists() and not force:
        return output_path

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output_path.parent) as temp_dir:
        archive_path = Path(temp_dir) / "online_retail.zip"
        workbook_path = Path(temp_dir) / "online_retail.xlsx"
        request = urllib.request.Request(
            DATASET_URL, headers={"User-Agent": "RetailX-analytics/1.0"}
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            with archive_path.open("wb") as archive_file:
                shutil.copyfileobj(response, archive_file)

        with zipfile.ZipFile(archive_path) as archive:
            workbooks = [
                member
                for member in archive.namelist()
                if Path(member).name.lower() == "online retail.xlsx"
            ]
            if len(workbooks) != 1:
                raise ValueError(
                    "Expected exactly one 'Online Retail.xlsx' in the UCI archive."
                )
            with archive.open(workbooks[0]) as source, workbook_path.open("wb") as target:
                shutil.copyfileobj(source, target)

        workbook_path.replace(output_path)
    return output_path


def main():
    parser = argparse.ArgumentParser(
        description="Download the UCI Online Retail dataset (CC BY 4.0)."
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--force", action="store_true", help="Replace an existing downloaded workbook."
    )
    args = parser.parse_args()
    print(download_dataset(args.output, force=args.force))


if __name__ == "__main__":
    main()
