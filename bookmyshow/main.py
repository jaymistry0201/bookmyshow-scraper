from quantum.CoreEngine import CoreEngine
import support

class MyMachine(CoreEngine):

    input_data = {}
    dependent_machine_data = {}

    def receiving(self, input_data, dependent_machine_data, callback):
        """Receiving
        :param input_data: Configure parameter values
        :param dependent_machine_data: Dependant/Previous machine data values
        :return: callback method to pass data and error into next step
        """
        data = {}
        error_list = []
        try:
            import time
            self.start_time = time.time()

            # Review Final data and Error list
            data = self.get_final_data()
            error_list = self.get_error_list()

            self.input_data = input_data
            self.dependent_machine_data = dependent_machine_data

            if getattr(self, 'machine_logger', None):
                self.machine_logger.info("Receiving step started.")
                self.machine_logger.info(f"Input data: {self.input_data}")

        except Exception as e:
            err_msg = f"Error : {str(e)}"
            error_list.append(err_msg)
        finally:
            callback(data, error_list)

    def pre_processing(self, callback):
        """Pre-Processing
        :return: callback method to pass data and error into next step
        """
        data = {}
        error_list = []
        try:
            # Updated Final data and Error list
            data = self.get_final_data()
            error_list = self.get_error_list()

            if getattr(self, 'machine_logger', None):
                self.machine_logger.info("Pre-processing step started.")

        except Exception as e:
            err_msg = f"Error : {str(e)}"
            error_list.append(err_msg)
        finally:
            callback(data, error_list)

    def processing(self, callback):
        """Processing
        :return: callback method to pass data and error into next step
        """
        data = {}
        error_list = []
        try:
            # Updated Final data and Error list
            data = self.get_final_data() or {}
            error_list = self.get_error_list() or []
            
            logger = getattr(self, 'machine_logger', None)
            if logger:
                logger.info("Starting processing step for BookMyShow scraper")
            else:
                import logging
                logger = logging.getLogger(__name__)
                logger.info("Starting processing step for BookMyShow scraper")
            
            city_raw = self.input_data.get("city", "ahmedabad")
            if isinstance(city_raw, list):
                cities = [str(c).lower().strip() for c in city_raw if str(c).strip()]
            else:
                cities = [c.lower().strip() for c in str(city_raw).split(",") if c.strip()]
            if not cities:
                cities = ["ahmedabad"]
            city = ", ".join(cities)
            categories = self.input_data.get("categories")
            urls = self.input_data.get("URLs")
            filters = self.input_data.get("filters", {})
            
            if not urls:
                url = self.input_data.get("URL")
                if url:
                    urls = [url]
                elif categories:
                    if isinstance(categories, str):
                        categories = [categories]
                    urls = []
                    for c in cities:
                        query_cats = []
                        for cat in categories:
                            cat_clean = cat.lower().strip()
                            if cat_clean in ["events", "all"]:
                                urls.append(f"https://in.bookmyshow.com/explore/events-{c}")
                            elif cat_clean in ["plays", "sports", "activities"]:
                                urls.append(f"https://in.bookmyshow.com/explore/{cat_clean}-{c}")
                            else:
                                query_cats.append(cat_clean)
                        if query_cats:
                            cats_joined = "|".join(query_cats)
                            urls.append(f"https://in.bookmyshow.com/explore/events-{c}?categories={cats_joined}")
                else:
                    urls = [f"https://in.bookmyshow.com/explore/events-{c}" for c in cities]
            
            # Merge root-level filter parameters directly defined in input_data
            all_filters = {}
            for key in ["dates", "date", "daygroups", "price", "pricegroup", "tags", "more_filters", "morefilters", "languages"]:
                if key in self.input_data:
                    all_filters[key] = self.input_data[key]
            
            # also merge with nested filters if any
            if "filters" in self.input_data and isinstance(self.input_data["filters"], dict):
                all_filters.update(self.input_data["filters"])
                
            if all_filters:
                mapped_filters = {}
                for k, v in all_filters.items():
                    k_clean = k.lower().strip()
                    if k_clean in ["dates", "date", "daygroups"]:
                        import re
                        if isinstance(v, list):
                            v_mapped = []
                            for item in v:
                                item_str = str(item).strip()
                                if item_str.startswith("custom:"):
                                    v_mapped.append(item_str)
                                elif re.match(r'^\d{8}-\d{8}$', item_str):
                                    v_mapped.append(f"custom:{item_str}")
                                else:
                                    v_mapped.append(item_str)
                            mapped_filters["daygroups"] = v_mapped
                        else:
                            item_str = str(v).strip()
                            if item_str.startswith("custom:"):
                                mapped_filters["daygroups"] = item_str
                            elif re.match(r'^\d{8}-\d{8}$', item_str):
                                mapped_filters["daygroups"] = f"custom:{item_str}"
                            else:
                                mapped_filters["daygroups"] = item_str
                    elif k_clean in ["price", "pricegroup"]:
                        if isinstance(v, list):
                            v_mapped = [item.replace("-", "to").replace(" ", "") for item in v]
                        else:
                            v_mapped = str(v).replace("-", "to").replace(" ", "")
                        mapped_filters["priceGroup"] = v_mapped
                    elif k_clean in ["tags", "more_filters", "morefilters"]:
                        mapped_filters["tags"] = v
                    else:
                        mapped_filters[k] = v
                
                import urllib.parse
                processed_urls = []
                for u in urls:
                    parsed = urllib.parse.urlparse(u)
                    query = urllib.parse.parse_qs(parsed.query)
                    
                    for k, v in mapped_filters.items():
                        if isinstance(v, list):
                            val_str = "|".join(v)
                        else:
                            val_str = str(v)
                        query[k] = [val_str]
                    
                    query_parts = []
                    for qk, qvs in query.items():
                        for qv in qvs:
                            query_parts.append(f"{qk}={qv}")
                    new_query = "&".join(query_parts)
                    
                    new_url = urllib.parse.urlunparse((
                        parsed.scheme,
                        parsed.netloc,
                        parsed.path,
                        parsed.params,
                        new_query,
                        parsed.fragment
                    ))
                    processed_urls.append(new_url)
                urls = processed_urls
            
            max_res_val = self.input_data.get("max_result") or self.input_data.get("max_results")
            if str(max_res_val).lower().strip() == "all":
                max_result = 999999
            else:
                try:
                    max_result = int(max_res_val) if max_res_val is not None else 100
                except ValueError:
                    max_result = 100
            
            logger.info("Target URLs to scrape:")
            for url in urls:
                logger.info(f"  - {url}")
            logger.info(f"Constructed {len(urls)} target URLs for city '{city}' (max_result: {max_result})")
            
            events = support.scrape_bookmyshow(
                urls,
                max_result=max_result,
                logger=logger
            )
            
            if isinstance(events, dict) and "error" in events:
                logger.error(f"Error scraping events: {events['error']}")
                error_list.append(events["error"])
            else:
                logger.info(f"Successfully scraped {len(events)} events")
                data["events"] = events

        except Exception as e:
            err_msg = f"Error : {str(e)}"
            if getattr(self, 'machine_logger', None):
                self.machine_logger.error(err_msg)
            error_list.append(err_msg)
        finally:
            if getattr(self, 'machine_logger', None):
                self.machine_logger.info("Finished processing step")
            callback(data, error_list)

    def post_processing(self, callback):
        """Post-Processing
        :return: callback method to pass data and error into next step
        """
        data = {}
        error_list = []
        try:
            # Updated Final data and Error list
            data = self.get_final_data()
            error_list = self.get_error_list()

            if getattr(self, 'machine_logger', None):
                self.machine_logger.info("Post-processing step started.")

        except Exception as e:
            err_msg = f"Error : {str(e)}"
            error_list.append(err_msg)
        finally:
            callback(data, error_list)

    def packaging_shipping(self, callback):
        """Packaging & Shipping
        :return: callback method to pass data and error into next step, This is final data to use into next machine
        """
        data = {}
        error_list = []
        try:
            # Updated Final data and Error list
            data = self.get_final_data()
            error_list = self.get_error_list()

            if getattr(self, 'machine_logger', None):
                self.machine_logger.info("Packaging & Shipping step started.")

            if hasattr(self, 'start_time') and self.start_time:
                import time
                elapsed = time.time() - self.start_time
                mins = int(elapsed // 60)
                secs = int(elapsed % 60)
                time_msg = f"Execution finished in {int(mins)} minutes and {int(secs)} seconds"
                if getattr(self, 'machine_logger', None):
                    self.machine_logger.info(time_msg)
                else:
                    import logging
                    logging.getLogger(__name__).info(time_msg)

        except Exception as e:
            err_msg = f"Error : {str(e)}"
            error_list.append(err_msg)
        finally:
            callback(data, error_list)

if __name__ == '__main__':
    # Create a machine instance and start the process
    machine = MyMachine()
    machine.start()
