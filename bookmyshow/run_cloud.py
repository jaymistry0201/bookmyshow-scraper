import json
import logging
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
machine_logger = logging.getLogger("bookmyshow_cloud")


def get_unique_output_path(base_path):
    """Return an unused file path using an incrementing integer suffix."""
    if not os.path.exists(base_path):
        return base_path
    root, ext = os.path.splitext(base_path)
    idx = 1
    while os.path.exists(f"{root}_{idx}{ext}"):
        idx += 1
    return f"{root}_{idx}{ext}"


def main():
    start_time = time.time()
    base_dir = os.path.dirname(os.path.abspath(__file__))
    input_path = os.path.join(base_dir, "input.json")

    try:
        with open(input_path, "r", encoding="utf-8") as f:
            raw_input = json.load(f)
        input_data = raw_input.get("input_data", raw_input)

        city_raw = os.environ.get("CITY_OVERRIDE", "").strip() or input_data.get("city", "ahmedabad")
        if isinstance(city_raw, list):
            cities = [str(c).lower().strip() for c in city_raw if str(c).strip()]
        else:
            cities = [c.lower().strip() for c in str(city_raw).split(",") if c.strip()]
        if not cities:
            cities = ["ahmedabad"]

        urls = [f"https://in.bookmyshow.com/explore/events-{c}" for c in cities]

        max_res_val = os.environ.get("MAX_RESULT_OVERRIDE", "").strip() or input_data.get("max_result", 100)
        if str(max_res_val).lower().strip() == "all":
            max_result = 999999
        else:
            try:
                max_result = int(max_res_val)
            except ValueError:
                max_result = 100

        machine_logger.info(f"Starting cloud scrape for cities={cities}, max_result={max_result}")
        events = support.scrape_bookmyshow(urls, max_result=max_result, logger=machine_logger)

        if isinstance(events, dict) and "error" in events:
            machine_logger.error(f"Scrape failed: {events['error']}")
            sys.exit(1)

        output_path = get_unique_output_path(os.path.join(base_dir, "output.json"))
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump({"events": events}, f, indent=2, ensure_ascii=False)

        machine_logger.info(f"Saved {len(events)} events to {output_path}")
    except Exception as e:
        machine_logger.error(f"Cloud runner error: {e}")
        sys.exit(1)
    finally:
        elapsed = time.time() - start_time
        elapsed_minutes = int(elapsed // 60)
        elapsed_seconds = int(elapsed % 60)
        machine_logger.info(f"Execution finished in {elapsed_minutes} minutes and {elapsed_seconds} seconds")


if __name__ == "__main__":
    main()
