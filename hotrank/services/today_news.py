import json
import logging
import os

from json_repair import repair_json

from config import api_response_url, news_sites
from hotrank.cache import redis_cache
from hotrank.model_client import ModelHTTPError, collect_model_text
from hotrank.schemas import HotTopicDetail, HotTopics
from hotrank.services.rank_data import load_rank_data
from hotrank.services.rss import generate_ai_rss
from parse_detail import parse_detail


NEWS_SYSTEM_PROMPT = "你是新闻编辑。请根据提供的新闻数据完成任务，并按指定格式返回 JSON。"


def parse_hot_topics_response(text):
    if not text or not text.strip():
        raise ValueError("AI response is empty")

    parsed = json.loads(repair_json(text))
    if not isinstance(parsed, dict):
        raise ValueError("AI response is invalid: expected object with hot_topics")

    topics = parsed.get("hot_topics")
    if not isinstance(topics, list):
        raise ValueError("AI response is invalid: hot_topics must be a list")
    if not topics:
        raise ValueError("AI response has no selected topics")

    for index, topic in enumerate(topics):
        if not isinstance(topic, dict):
            raise ValueError(
                f"AI response is invalid: hot_topics[{index}] must be an object"
            )

    return topics


def parse_summary_response(text):
    summary = json.loads(repair_json(text))
    fields = ("hot_content", "hot_tag")
    if not isinstance(summary, dict) or not all(
        isinstance(summary.get(field), str) and summary[field].strip()
        for field in fields
    ):
        raise ValueError("AI response is missing hot_content or hot_tag")
    return {field: summary[field].strip() for field in fields}


async def request_news_json(prompt, schema, parse_response):
    messages = {"system": NEWS_SYSTEM_PROMPT, "user": prompt}
    base_url = os.getenv("NEWAPI_BASE_URL", "").strip().rstrip("/")
    response_url = f"{base_url}/responses" if base_url else api_response_url
    model_name = os.getenv("TODAY_NEWS_MODEL") or "deepseek-v4.1-flash"
    api_key = os.getenv("TODAY_NEWS_API_KEY")
    for attempt in range(3):
        text = await collect_model_text(
            messages,
            schema,
            model_name=model_name,
            response_url=response_url,
            trust_env=True,
            api_key=api_key,
        )
        try:
            return parse_response(text)
        except ValueError:
            if attempt == 2:
                raise
            logging.warning("Invalid Today News JSON, retrying")


async def generate_today_top_news(pg_pool):
    rank_data = await load_rank_data(pg_pool, "hot")
    candidates = [
        {
            "hot_label": item["hot_label"],
            "hot_url": item["hot_url"],
            "hot_value": item.get("hot_value"),
            "hot_source": site["name"],
        }
        for site in rank_data["data"]
        if site.get("name") in news_sites
        for item in site["data"]
        if item.get("hot_label") and item.get("hot_url")
    ]
    if not candidates:
        return {"code": 200, "msg": "success", "data": []}

    summaries = []
    error_message = "未能生成新闻摘要，请稍后重试"
    try:
        topics = await request_news_json(
            "请从下方数据中选出最多5条要闻，保留原标题、链接、热度和来源。"
            '返回 JSON，格式为 {"hot_topics":[{"hot_label":"","hot_url":"",'
            '"hot_value":"","hot_source":""}]}。\n'
            + json.dumps(candidates, ensure_ascii=False),
            HotTopics.model_json_schema(),
            parse_hot_topics_response,
        )
        candidates_by_url = {item["hot_url"]: item for item in candidates}
        for selected in topics[:5]:
            url = selected.get("hot_url")
            topic = candidates_by_url.pop(url, None) if isinstance(url, str) else None
            if topic is None:
                continue
            try:
                [article] = await parse_detail([topic])
            except Exception:
                logging.exception("Today News could not load an article")
                continue
            try:
                summary = await request_news_json(
                    "用最多100字总结下方新闻（不要添加年份），并给出一个4字类型标签。"
                    '返回 JSON，格式为 {"hot_content":"摘要","hot_tag":"类型标签"}。\n'
                    + json.dumps(article, ensure_ascii=False),
                    HotTopicDetail.model_json_schema(),
                    parse_summary_response,
                )
            except ModelHTTPError:
                raise
            except Exception:
                logging.exception("Today News could not summarize an article")
                continue
            summaries.append({**article, **summary})
    except ModelHTTPError as exc:
        if exc.status == 402:
            error_message = "新闻 AI 服务计费受限，请检查账户余额（HTTP 402）"
        else:
            error_message = f"新闻 AI 接口请求失败（HTTP {exc.status}）"
    except ValueError as exc:
        error_message = f"新闻 AI 返回格式异常：{exc}"
    except Exception:
        logging.exception("Today News model request failed")
        error_message = "新闻 AI 接口暂时不可用，请稍后重试"

    if not summaries:
        return {"code": 500, "msg": error_message, "data": []}

    await redis_cache.setex("todayTopNews", 3600, json.dumps(summaries, ensure_ascii=False))
    generate_ai_rss(summaries)
    return {"code": 200, "msg": "success", "data": summaries}
