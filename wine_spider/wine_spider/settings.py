TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"

BOT_NAME = "wine_spider"
SPIDER_MODULES = ["wine_spider.spiders"]
NEWSPIDER_MODULE = "wine_spider.spiders"

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36"

ROBOTSTXT_OBEY = False

CONCURRENT_REQUESTS = 16

FEED_EXPORT_ENCODING = "utf-8"
LOG_LEVEL = "DEBUG"

AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 1.0
AUTOTHROTTLE_MAX_DELAY = 3
AUTOTHROTTLE_TARGET_CONCURRENCY = 16

DOWNLOADER_MIDDLEWARES = {
   'wine_spider.middlewares.playwright_resource_blocker_middleware.PlaywrightResourceBlockerMiddleware': 200,
   'wine_spider.middlewares.request_timing_middleware.RequestTimingMiddleware': 100,
   'wine_spider.middlewares.request_delay_middleware.RequestDelayMiddleware': 90,
   'wine_spider.middlewares.proxy_middleware.ProxyPoolMiddleware': 350,
}

PROXY_POOL_ENABLED = False

DOWNLOAD_HANDLERS = {
    "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
    "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
}

PLAYWRIGHT_LAUNCH_OPTIONS = { 
   "headless": True 
}

ITEM_PIPELINES = {
   "wine_spider.pipelines.AuctionStoragePipeline": 100,
   "wine_spider.pipelines.LotPipeline": 200,
   "wine_spider.pipelines.LwinMatchingPipeline": 400,
   "wine_spider.pipelines.AuctionSalesAggregatorPipeline": 500,
    "wine_spider.pipelines.FxRatesStoragePipeline": 600,
}

PLAYWRIGHT_PROCESS_RESPONSE = True

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'loggers': {
        'scrapy-playwright': {
            'level': 'WARNING',
        }
    },
}

import logging
logging.getLogger('scrapy-playwright').setLevel(logging.WARNING)


