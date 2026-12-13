import json
import logging
import time
import traceback

from fastapi import HTTPException

from common import (
    parse_acfun,
    parse_anquanke,
    parse_bilibili_hot,
    parse_common,
    parse_coolan,
    parse_csdn,
    parse_douban,
    parse_douyin_hot,
    parse_hupu,
    parse_juejin_hot,
    parse_linuxdo,
    parse_mcpmarket,
    parse_openeye,
    parse_pengpai,
    parse_pmcaff,
    parse_shaoshupai_hot,
    parse_tencent_news,
    parse_tieba_topic,
    parse_toutiao_hot,
    parse_wallstreetcn,
    parse_weibo_hot_search,
    parse_woshipm,
    parse_wx_read_rank,
    parse_xueqiu,
    parse_yiche,
    parse_youshedubao,
    parse_youxiputao,
    parse_zhanku,
    parse_zhihu_hot_list,
    parse_zongheng,
)
from hotrank.cache import redis_cache
from hotrank.services.latest_board import (
    fetch_boards, fetch_source_board, fetch_staged_boards, is_board_source, primary_enabled,
)
from hotrank.services.rss import generate_rank_rss


PARSER_REGISTRY = {
    "zhihu_hot_list": parse_zhihu_hot_list,
    "mcpmarket": parse_mcpmarket,
    "weibo_hot_search": parse_weibo_hot_search,
    "bilibili_hot": parse_bilibili_hot,
    "douyin_hot": parse_douyin_hot,
    "juejin_hot": parse_juejin_hot,
    "shaoshupai_hot": parse_shaoshupai_hot,
    "tieba_topic": parse_tieba_topic,
    "toutiao_hot": parse_toutiao_hot,
    "wx_read_rank": parse_wx_read_rank,
    "acfun": parse_acfun,
    "anquanke": parse_anquanke,
    "csdn": parse_csdn,
    "openeye": parse_openeye,
    "pmcaff": parse_pmcaff,
    "tencent_news": parse_tencent_news,
    "woshipm": parse_woshipm,
    "xueqiu": parse_xueqiu,
    "yiche": parse_yiche,
    "youshedubao": parse_youshedubao,
    "youxiputao": parse_youxiputao,
    "zhanku": parse_zhanku,
    "zongheng": parse_zongheng,
    "hupu": parse_hupu,
    "wallstreetcn": parse_wallstreetcn,
    "coolan": parse_coolan,
    "pengpai": parse_pengpai,
    "linuxdo": parse_linuxdo,
}


def _parse_board(item, row):
    source = item["tablename"]
    record = {"data": json.loads(row["data"])}
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(row["insert_time"]))
    if source == "douban_movie":
        koubei, beimei = parse_douban(record)
        return [
            {"name": "豆瓣电影一周口碑榜", "data": koubei, "insert_time": stamp, "id": 998},
            {"name": "豆瓣电影北美票房榜", "data": beimei, "insert_time": stamp, "id": 999},
        ]
    parser = PARSER_REGISTRY.get(source, parse_common)
    return [{"name": item["name"], "data": parser(record), "insert_time": stamp}]


async def _load_board(conn, item, boards):
    source = item["tablename"]
    if source in boards:
        try:
            cards = _parse_board(item, boards[source])
            if any(card["data"] for card in cards):
                return cards
        except Exception as exc:
            logging.warning("Invalid current board for %s (%s), using fallback",
                            source, type(exc).__name__)
    for row in await fetch_staged_boards(conn, source):
        try:
            cards = _parse_board(item, row)
            if any(card["data"] for card in cards):
                return cards
        except Exception as exc:
            logging.warning("Invalid staged board for %s (%s)", source, type(exc).__name__)
    if primary_enabled():
        logging.warning("Emergency legacy board read for %s", source)
    legacy = await fetch_source_board(conn, source)
    return _parse_board(item, legacy) if legacy else []


async def load_rank_data(pg_pool, item_id: str):
    if item_id != "hot":
        return {"error": "Invalid value"}

    cache_key = "rank"
    try:
        cached_data = await redis_cache.get(cache_key)
        if cached_data:
            return {
                "code": 200,
                "msg": "success",
                "data": json.loads(cached_data),
            }
    except Exception as exc:
        logging.error(f"Redis error: {exc}")

    try:
        data = []
        try:
            blog_data = await redis_cache.get("myblog")
            if blog_data:
                data.append(json.loads(blog_data))
        except Exception as exc:
            logging.error(f"Redis get error: {exc}")

        table_dict = json.loads(await redis_cache.get("card_table"))
        async with pg_pool.acquire() as conn:
            boards = await fetch_boards(conn, table_dict)
            for item in table_dict:
                collection_name = item.get("tablename") if isinstance(item, dict) else None
                if not is_board_source(collection_name):
                    continue
                try:
                    data.extend(await _load_board(conn, item, boards))
                except Exception as exc:
                    logging.error(f"Error parsing {collection_name}: {exc}")
                    logging.error(traceback.format_exc())

        try:
            await redis_cache.setex(
                cache_key,
                3600,
                json.dumps(data, ensure_ascii=False),
            )
        except Exception as exc:
            logging.error(f"Redis setex error: {exc}")

        generate_rank_rss(data)
        return {
            "code": 200,
            "msg": "success",
            "data": data,
        }
    except Exception as exc:
        logging.error(f"Postgresql error: {exc}")
        logging.error(traceback.format_exc())
        raise HTTPException(
            status_code=500,
            detail="Internal Server Error",
        ) from exc
