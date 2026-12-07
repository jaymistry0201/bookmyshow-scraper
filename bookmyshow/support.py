import primp
import json
import re
import time
import random
import requests
import uuid
import urllib.parse
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

def extract_initial_state(html):
    """
    Robust brace-counting JSON decoder to extract window.__INITIAL_STATE__
    directly from raw BookMyShow HTML.
    """
    match = re.search(r'window\.__INITIAL_STATE__\s*=\s*(\{)', html)
    if not match:
        return None
    start_idx = match.start(1)
    
    brace_count = 0
    in_string = False
    escape = False
    string_char = None
    
    for i in range(start_idx, len(html)):
        char = html[i]
        
        if escape:
            escape = False
            continue
            
        if char == '\\':
            escape = True
            continue
            
        if in_string:
            if char == string_char:
                in_string = False
            continue
            
        if char in ['"', "'"]:
            in_string = True
            string_char = char
            continue
            
        if char == '{':
            brace_count += 1
        elif char == '}':
            brace_count -= 1
            if brace_count == 0:
                json_str = html[start_idx:i+1]
                try:
                    return json.loads(json_str)
                except Exception:
                    return None
                
    return None

def extract_event_meta(state_data):
    meta = {
        "date_range": "",
        "start_time": "",
        "duration": "",
        "age_limit": "",
        "Artists": "",
        "artists": "",
        "artists_fallback": [],
        "language": "",
        "genre": "",
        "venue": "",
        "address": "",
        "price": "",
        "category": "",
        "date": ""
    }

    try:
        queries = state_data.get("eventsSynopsisApi", {}).get("queries", {})
        
        # Merge all widgets across all queries (getPrimaryData and getPrimarySessionData)
        widgets = {}
        for q_val in queries.values():
            if not isinstance(q_val, dict):
                continue
            w = q_val.get("data", {}).get("widgets", {})
            if isinstance(w, dict):
                widgets.update(w)
                
            # Also get category/genre from analytics
            analytics = q_val.get("data", {}).get("meta", {}).get("analytics", {})
            if analytics:
                meta["language"] = analytics.get("language") or meta["language"]
                meta["genre"] = analytics.get("genre") or analytics.get("category") or meta["genre"]
                meta["category"] = analytics.get("category") or meta["category"]
                
                # Check for artists label (fallback for events lacking explicit widgets)
                label_val = analytics.get("label")
                if label_val and not meta["artists_fallback"]:
                    names = [n.strip() for n in label_val.split(",") if n.strip()]
                    if names:
                        meta["artists_fallback"] = names

        # Extract categories/tags from EVENT_TAGS_AND_INTERESTED widget
        tags_interested = widgets.get("EVENT_TAGS_AND_INTERESTED", {})
        tags = []
        for card in tags_interested.get("cards", []):
            name = card.get("name")
            if name:
                tags.append(name.strip())
        if tags:
            meta["category"] = ", ".join(tags)

        # Parse date schemas from seo queries to determine ticket prices
        try:
            seo_queries = state_data.get("seo", {}).get("queries", {})
            for q_path, q_val in seo_queries.items():
                event_schemas = q_val.get("data", {}).get("ldSchema", {}).get("eventSchema", [])
                prices = []
                for schema in event_schemas:
                    offers = schema.get("offers", {})
                    offer_list = offers.get("offers", []) if isinstance(offers, dict) else []
                    for offer in offer_list:
                        p = offer.get("price")
                        if p is not None:
                            try:
                                prices.append(float(p))
                            except ValueError:
                                pass
                if prices:
                    min_price = min(prices)
                    meta["price"] = f"₹ {int(min_price)} onwards"
        except Exception:
            pass
            
        desktop_details = widgets.get("DESKTOP_EVENT_DETAILS", {})
        cards = desktop_details.get("cards", [])
        
        for card in cards:
            icon_url = (card.get("icon") or card.get("image") or {}).get("url", "").lower()
            
            # Find the text in the components
            texts = []
            if "text" in card:
                for text_item in card["text"]:
                    for component in text_item.get("components", []):
                        t = component.get("text")
                        if t:
                            texts.append(t.strip())
            
            if not texts:
                continue
                
            combined_text = " | ".join(texts)
            
            # Match metadata items based on icon filename tags
            if any(x in icon_url for x in ["calendar", "date"]):
                meta["date"] = combined_text
                meta["date_range"] = combined_text
            elif any(x in icon_url for x in ["time", "clock"]):
                meta["start_time"] = combined_text
            elif any(x in icon_url for x in ["duration", "hourglass"]):
                meta["duration"] = combined_text
            elif any(x in icon_url for x in ["language", "speech"]):
                meta["language"] = combined_text
            elif any(x in icon_url for x in ["age_limit", "age-limit", "/age", "age_"]) or ("limit" in icon_url and "language" not in icon_url):
                meta["age_limit"] = combined_text
            elif any(x in icon_url for x in ["genre", "tag"]):
                meta["genre"] = combined_text
            elif any(x in icon_url for x in ["location", "venue", "map"]):
                meta["venue"] = combined_text

        # Extract address details from ABOUT_THE_EVENT/ABOUT widget
        about_widget = widgets.get("ABOUT_THE_EVENT") or widgets.get("ABOUT") or {}
        address_found = ""
        for card in about_widget.get("cards", []):
            for text_item in card.get("text", []):
                for component in text_item.get("components", []):
                    t = component.get("text") or ""
                    if "venue address:" in t.lower() or "address:" in t.lower():
                        address_found = t.replace("Venue Address:", "").replace("venue address:", "").replace("Address:", "").replace("address:", "").strip()
                        break
                if address_found:
                    break
            if address_found:
                break
        if address_found:
            meta["address"] = address_found

        # Extract ticket prices — check CTA, CTAS, and BOOK_CTA widgets
        def _extract_price_from_widget(widget):
            for card in widget.get("cards", []):
                for text_item in card.get("text", []):
                    for component in text_item.get("components", []):
                        t = component.get("text") or ""
                        if "\u20b9" in t or "onwards" in t.lower() or "free" in t.lower():
                            return t.strip()
            return ""
        
        for widget_key in ("CTA", "CTAS", "BOOK_CTA"):
            price = _extract_price_from_widget(widgets.get(widget_key) or {})
            if price:
                meta["price"] = price
                break

    except Exception:
        pass
        
    # Check if the event is closed
    try:
        queries = state_data.get("eventsSynopsisApi", {}).get("queries", {})
        session_data = queries.get("getPrimarySessionData", {}).get("data", {})
        event_status = session_data.get("meta", {}).get("analytics", {}).get("event_status")
        if event_status == "closed":
            if not meta.get("price"):
                meta["price"] = "Event Closed"
            if not meta.get("venue"):
                meta["venue"] = "Event Closed"
    except Exception:
        pass
        
    return meta

_BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "sec-ch-ua": '"Chromium";v="131", "Google Chrome";v="131", "Not_A Brand";v="24"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "Upgrade-Insecure-Requests": "1",
    "Connection": "keep-alive",
}

def fetch_details(event, log_error, session):
    url = event.get("url", "")
    event_id = event.get("event_code")
    if not event_id:
        m = re.search(r'(ET\d+)', url)
        if m:
            event_id = m.group(1)
        else:
            event_id = url.rstrip("/").split("/")[-1]

    # --- Strategy 1: High-Speed Official Synopsis API ---
    if event_id and event_id.upper().startswith("ET"):
        api_headers = {
            "accept": "application/json, text/plain, */*",
            "x-app-code": "WEB",
            "x-platform": "WEB",
            "x-platform-code": "DESKTOP-WEB",
            "referer": url
        }
        for api_attempt in range(3):
            try:
                time.sleep(random.uniform(0.05, 0.15))
                req_client = session if api_attempt == 0 else primp.Client(
                    impersonate=random.choice(["chrome", "edge", "safari", "firefox"]),
                    impersonate_os="windows"
                )
                sec_sess_url = f"https://in.bookmyshow.com/api/le/v2/synopsis/primary-sessions/{event_id}"
                r_sess = req_client.get(sec_sess_url, headers=api_headers, timeout=10)
                
                if r_sess.status_code == 200:
                    sess_json = r_sess.json()
                    
                    # Fetch primary synopsis for ABOUT_THE_EVENT venue address
                    prim_json = {}
                    try:
                        prim_url = f"https://in.bookmyshow.com/api/le/v2/synopsis/primary/{event_id}"
                        r_prim = session.get(prim_url, headers=api_headers, timeout=8)
                        if r_prim.status_code == 200:
                            prim_json = r_prim.json()
                    except Exception:
                        pass
                    
                    state_data = {
                        "eventsSynopsisApi": {
                            "queries": {
                                "getPrimarySessionData": sess_json,
                                "getPrimaryData": prim_json
                            }
                        }
                    }
                    meta = extract_event_meta(state_data)
                    
                    # Fetch secondary synopsis API if artists needed
                    category_lower = (meta.get("category") or event.get("category") or "").lower()
                    genre_lower = (meta.get("genre") or event.get("genre") or "").lower()
                    
                    should_fetch_artists = True
                    if meta.get("artists_fallback"):
                        fallback_list = meta["artists_fallback"]
                        meta["Artists"] = fallback_list[0] if len(fallback_list) == 1 else fallback_list
                        should_fetch_artists = False
                    elif category_lower or genre_lower:
                        skip_keywords = ["workshop", "craft", "food", "drink", "spirituality", "meetup", "wellness", "education", "course", "exhibition", "conference", "business", "kids", "science", "travel", "photography", "writing", "reading", "cooking", "baking", "painting", "pottery", "clay", "resin", "mosaic", "yoga", "fitness"]
                        should_fetch_artists = not any(k in category_lower or k in genre_lower for k in skip_keywords)

                    if should_fetch_artists:
                        sec_url = f"https://in.bookmyshow.com/api/le/v2/synopsis/secondary/{event_id}"
                        try:
                            sec_r = session.get(sec_url, headers=api_headers, timeout=8)
                            if sec_r.status_code == 200:
                                sec_data = sec_r.json()
                                sec_widgets = sec_data.get("data", {}).get("widgets", {})
                                artists_list = []
                                for wk, wval in sec_widgets.items():
                                    if any(x in wk.lower() for x in ["artist", "cast", "crew"]):
                                        for card in wval.get("cards", []):
                                            c_texts = []
                                            for text_item in card.get("text", []):
                                                for comp in text_item.get("components", []):
                                                    t = comp.get("text")
                                                    if t:
                                                        c_texts.append(t.strip())
                                            if c_texts:
                                                name = c_texts[0]
                                                role = c_texts[1] if len(c_texts) > 1 else ""
                                                formatted = f"{name} ({role})" if role else name
                                                artists_list.append(formatted)
                                if artists_list:
                                    meta["Artists"] = artists_list[0] if len(artists_list) == 1 else artists_list
                        except Exception:
                            pass

                    if not meta.get("Artists") and meta.get("artists_fallback"):
                        fallback_list = meta["artists_fallback"]
                        meta["Artists"] = fallback_list[0] if len(fallback_list) == 1 else fallback_list

                    for k, v in meta.items():
                        if k in ["artists", "artists_fallback"]:
                            continue
                        if v:
                            event[k] = v
                    return
                elif r_sess.status_code == 404:
                    break
                elif r_sess.status_code in (429, 403):
                    time.sleep((2 ** api_attempt) + random.uniform(1.0, 2.5))
                else:
                    time.sleep(0.5)
            except Exception:
                if api_attempt < 2:
                    time.sleep(0.5)

    # --- Strategy 2: HTML Fallback (for non-standard / legacy pages) ---
    _impersonations = ["chrome", "edge", "safari", "firefox"]
    max_retries = 2
    for attempt in range(max_retries):
        try:
            if attempt == 0:
                r = session.get(url, headers=_BROWSER_HEADERS, timeout=12)
                impersonate = "shared"
            else:
                impersonate = _impersonations[(attempt - 1) % len(_impersonations)]
                with primp.Client(impersonate=impersonate, impersonate_os="windows") as retry_session:
                    r = retry_session.get(url, headers=_BROWSER_HEADERS, timeout=12)

            if r.status_code == 403 or (r.status_code == 200 and ("sorry, you have been blocked" in r.text.lower() or "just a moment" in r.text.lower())):
                log_error(f"WARNING: Cloudflare block detected on details page ({url})! Retrying with {impersonate}...")
                time.sleep(2)
                continue

            if r.status_code == 200:
                state_data = extract_initial_state(r.text)
                if not state_data:
                    time.sleep(1)
                    continue

                meta = extract_event_meta(state_data)
                critical_fields = ["date", "duration", "price"]
                if all(not meta.get(field) for field in critical_fields):
                    time.sleep(1)
                    continue

                for k, v in meta.items():
                    if k in ["artists", "artists_fallback"]:
                        continue
                    if v:
                        event[k] = v
                return
            else:
                time.sleep(1)
        except Exception as e:
            if attempt == max_retries - 1:
                log_error(f"Error fetching details for {url}: {str(e)}")

    log_error(f"Max retries exhausted for details page: {url}")

def scrape_bookmyshow(explore_urls, max_result=100, logger=None):
    def log_info(msg):
        if logger:
            logger.info(msg)
        else:
            print(msg)
            
    def log_error(msg):
        if logger:
            logger.error(msg)
        else:
            print(msg)

    events = []
    seen_urls = set()
    
    # Build shared primp Client with Chrome impersonation
    session = primp.Client(impersonate="chrome", impersonate_os="windows")
    
    # Discover target event URLs directly from the explore pages using primp
    for url in explore_urls:
        log_info(f"Navigating to explore URL: {url} using primp...")
        try:
            r = None
            for exp_attempt in range(3):
                if exp_attempt > 0:
                    wait_sec = (2 ** exp_attempt) + random.uniform(1.0, 2.5)
                    log_info(f"Rate-limited (429) on explore page, retrying in {wait_sec:.1f}s...")
                    time.sleep(wait_sec)
                    session = primp.Client(
                        impersonate=random.choice(["chrome", "edge", "safari", "firefox"]),
                        impersonate_os="windows"
                    )
                r = session.get(url, timeout=20)
                if r.status_code != 429:
                    break
            
            if r.status_code == 200:
                state_data = extract_initial_state(r.text)
                if not state_data:
                    log_error(f"Failed to find/parse initial state for explore page: {url}")
                    continue
                
                seo_queries = state_data.get("seo", {}).get("queries", {})
                found_on_page = 0
                for q_val in seo_queries.values():
                    elements = q_val.get("data", {}).get("ldSchema", {}).get("itemListSchema", {}).get("itemListElement", [])
                    for el in elements:
                        item = el.get("item", {})
                        href = item.get("url") or el.get("url")
                        if not href:
                            continue
                        if not href.startswith("http"):
                            href = "https://in.bookmyshow.com" + href
                            
                        if href in seen_urls:
                            continue
                        seen_urls.add(href)
                        found_on_page += 1
                        
                        name = item.get("name") or el.get("name") or ""
                        image_url = item.get("image") or ""
                        
                        loc = item.get("location", {})
                        venue = loc.get("name") or ""
                        address = ""
                        if isinstance(loc.get("address"), dict):
                            address = loc.get("address", {}).get("addressLocality") or ""
                        
                        m_code = re.search(r'(ET\d+)', href)
                        event_code = m_code.group(1) if m_code else ""
                        
                        events.append({
                            "title": name,
                            "url": href,
                            "event_code": event_code,
                            "venue": venue,
                            "address": address,
                            "image_url": image_url,
                            "price": "",
                            "duration": "",
                            "date": "",
                            "date_range": "",
                            "start_time": "",
                            "age_limit": "",
                            "category": "",
                            "genre": "",
                            "language": ""
                        })
                log_info(f"Discovered {found_on_page} initial events from {url}")
                
                if len(events) >= max_result:
                    continue
                    
                # START API PAGINATION
                parsed_url = urllib.parse.urlparse(url)
                query_params = urllib.parse.parse_qs(parsed_url.query)
                region = query_params.get("region", [""])[0]
                cat = query_params.get("cat", [""])[0]
                
                if "/explore/events-" in parsed_url.path:
                    city_slug = parsed_url.path.split("/explore/events-")[-1].strip("/")
                    # extract bmsId from primp cookies
                    bms_id = session.get_cookies(url).get("bmsId", "").strip('"')
                    
                    if city_slug and bms_id:
                        scroll_id = str(uuid.uuid4())
                        api_url = f"https://in.bookmyshow.com/api/explore/v1/discover/events-{city_slug}"
                        
                        headers = {
                            "accept": "application/json, text/plain, */*",
                            "accept-language": "en-US,en;q=0.9",
                            "x-app-code": "WEB",
                            "x-platform": "WEB",
                            "x-platform-code": "DESKTOP-WEB",
                            "x-region-slug": city_slug,
                            "x-bms-id": bms_id,
                            "referer": url
                        }
                        if region:
                            headers["x-region-code"] = region.upper()
                            
                        page_id = 1
                        consecutive_empty = 0
                        
                        while len(events) < max_result:
                            page_id += 1
                            params = {
                                "embedded": "true",
                                "scrollId": scroll_id,
                                "pageId": str(page_id)
                            }
                            if region:
                                params["region"] = region.upper()
                            if cat:
                                params["cat"] = cat.upper()
                                
                            delay = random.uniform(0.1, 0.25)
                            time.sleep(delay)
                                
                            log_info(f"Fetching API Pagination {api_url} Page {page_id}...")
                            try:
                                r_api = session.get(api_url, params=params, headers=headers, timeout=20)
                                if r_api.status_code == 200:
                                    data = r_api.json()
                                    
                                    new_scroll_id = data.get("scrollId")
                                    if new_scroll_id:
                                        scroll_id = new_scroll_id
                                        
                                    new_on_page = 0
                                    for listing in data.get("listings", []):
                                        for card in listing.get("cards", []):
                                            href = card.get("ctaUrl")
                                            if not href:
                                                continue
                                            
                                            if not href.startswith("http"):
                                                href = "https://in.bookmyshow.com" + href
                                                
                                            if href in seen_urls:
                                                continue
                                                
                                            seen_urls.add(href)
                                            new_on_page += 1
                                            title = card.get("seoText") or card.get("analytics", {}).get("title") or ""
                                            image_url = card.get("image", {}).get("url") or ""
                                            event_code = card.get("analytics", {}).get("event_code") or ""
                                            if not event_code:
                                                m_c = re.search(r'(ET\d+)', href)
                                                event_code = m_c.group(1) if m_c else ""
                                            
                                            # Extract pre-filled details from card texts
                                            card_texts = []
                                            for t_item in card.get("text", []):
                                                for c_comp in t_item.get("components", []):
                                                    if c_comp.get("text"):
                                                        card_texts.append(c_comp["text"].strip())
                                            card_venue = card_texts[1] if len(card_texts) > 1 else ""
                                            card_cat = card_texts[2] if len(card_texts) > 2 else ""
                                            card_price = card_texts[3] if len(card_texts) > 3 else ""
                                            
                                            events.append({
                                                "title": title,
                                                "url": href,
                                                "event_code": event_code,
                                                "venue": card_venue,
                                                "address": "",
                                                "image_url": image_url,
                                                "price": card_price,
                                                "duration": "",
                                                "date": "",
                                                "date_range": "",
                                                "start_time": "",
                                                "age_limit": "",
                                                "category": card_cat,
                                                "genre": "",
                                                "language": ""
                                            })
                                    log_info(f"API Page {page_id}: Found {new_on_page} new unique events.")
                                    if new_on_page == 0:
                                        consecutive_empty += 1
                                        if consecutive_empty >= 2:
                                            log_info("No new unique events found. Stopping pagination.")
                                            break
                                    else:
                                        consecutive_empty = 0
                                else:
                                    log_error(f"API pagination failed with status: {r_api.status_code}. Falling back to scraped events.")
                                    break
                            except Exception as e:
                                log_error(f"API pagination error: {str(e)}")
                                break
                
            elif r.status_code == 429:
                log_error("Banned/Rate-limited by BookMyShow (HTTP 429). Stopping scraper.")
                return {"error": "Rate limited (HTTP 429) by BookMyShow."}
            else:
                log_error(f"Explore page request failed with status: {r.status_code}")
        except Exception as e:
            log_error(f"Error fetching explore page: {str(e)}")
            
    events = events[:max_result]
    total_tasks = len(events)
    if total_tasks == 0:
        log_info("No events found to scrape.")
        return []
        
    log_info(f"Fetching details for {total_tasks} events in parallel using high-speed synopsis API...")
    
    completed = 0
    counter_lock = Lock()
    
    def fetch_wrapper(ev):
        nonlocal completed, session
        with counter_lock:
            current_session = session
        fetch_details(ev, log_error, current_session)
        with counter_lock:
            completed += 1
            if completed % 250 == 0 and completed < total_tasks:
                new_imp = random.choice(["chrome", "edge", "safari", "firefox"])
                session = primp.Client(impersonate=new_imp, impersonate_os="windows")
                log_info(f"Rotated primp.Client (impersonate={new_imp}) after {completed} events.")
            if completed % 25 == 0 or completed == total_tasks:
                log_info(f"Progress: Successfully populated details for {completed}/{total_tasks} events...")
                
    # Balanced connection pool with 5 workers to avoid sustained 429s on 2,500+ event stress tests
    with ThreadPoolExecutor(max_workers=5) as executor:
        list(executor.map(fetch_wrapper, events))
            
    # Reorder keys to match BookMyShow UI details section card order:
    ordered_events = []
    key_order = [
        "title",
        "url",
        "image_url",
        "date",
        "date_range",
        "start_time",
        "duration",
        "age_limit",
        "Artists",
        "language",
        "genre",
        "venue",
        "address",
        "price",
        "category"
    ]
    for ev in events:
        ordered_ev = {}
        for key in key_order:
            ordered_ev[key] = ev.get(key, "")
        for key, val in ev.items():
            if key not in ordered_ev and key != "event_code":
                ordered_ev[key] = val
        ordered_events.append(ordered_ev)
        
    return ordered_events

if __name__ == "__main__":
    urls = [
        "https://in.bookmyshow.com/explore/events-ahmedabad",
        "https://in.bookmyshow.com/explore/plays-ahmedabad"
    ]
    res = scrape_bookmyshow(urls, 10)
    print(f"Extracted {len(res)} events")
