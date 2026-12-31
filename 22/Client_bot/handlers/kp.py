import hashlib
import json
import logging

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.constants import ParseMode
from telegram.error import NetworkError
from telegram.ext import ContextTypes

from config import ADMIN_CHAT_ID, MENU, WAIT_KP_DISCOUNT, BRAND_NAME, LEAD_KP_SENT
from helpers import (
    md_escape, log_action, send_menu, fmt_money, now_str,
    get_lead, update_lead, calculate_project_cost, format_kp_text,
)
from kp_pdf import generate_kp_pdf

logger = logging.getLogger(__name__)


def _is_admin(update):
    return bool(update.effective_user and update.effective_user.id == ADMIN_CHAT_ID)


def _load_state(lead):
    try:
        raw = lead.get("calc_json")
        if raw:
            d = json.loads(raw)
            if isinstance(d, dict) and "discount_pct" in d:
                return {"discount_pct": float(d.get("discount_pct") or 0), "sent_fingerprint": d.get("sent_fingerprint")}
    except Exception:
        pass
    return {"discount_pct": 0.0}


def _save_state(lead_id, state):
    update_lead(lead_id, calc_json=json.dumps(state, ensure_ascii=False))


def _kp_kb(lead_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💬 Изменить скидку %", callback_data=f"kp_discount_{lead_id}")],
        [InlineKeyboardButton("📄 PDF предпросмотр (мне)", callback_data=f"kp_pdf_{lead_id}")],
        [InlineKeyboardButton("📤 Отправить КП клиенту", callback_data=f"kp_send_{lead_id}")],
        [InlineKeyboardButton("🔙 К заявке", callback_data=f"adm_lead_{lead_id}")],
    ])


async def show_kp(update, context, lead_id=None) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    if lead_id is None:
        try: lead_id = int((q.data or "").replace("lead_kp_", "").replace("kp_open_", ""))
        except (ValueError, TypeError): return MENU
    if q: await q.answer()

    lead = get_lead(lead_id)
    if not lead:
        await q.message.reply_text("Заявка не найдена."); return MENU

    project_json = lead.get("project_json") or ""
    state = _load_state(lead)
    calc_sale = calculate_project_cost(project_json, discount_pct=state["discount_pct"], mode="sale")
    calc_purchase = calculate_project_cost(project_json, discount_pct=0, mode="purchase")

    purchase_total = calc_purchase["total"]
    sale_total = calc_sale["total"]
    margin = sale_total - purchase_total
    margin_pct = (margin / sale_total * 100) if sale_total > 0 else 0
    disc = state.get("discount_pct") or 0

    header = (
        f"💼 *КП для мастера — заявка #{lead_id}*\n\n"
        f"📦 *Себестоимость:* {fmt_money(purchase_total)} BYN\n"
        f"💰 *Цена продажи:* {fmt_money(sale_total)} BYN\n"
        f"📈 *Маржа:* {fmt_money(margin)} BYN ({fmt_money(margin_pct)}%)\n"
    )
    if disc > 0:
        header += (
            f"🏷 *Скидка:* {fmt_money(disc)}% "
            f"(-{fmt_money(calc_sale.get('discount_amount') or 0)} BYN)\n"
        )
    header += (
        "\n_Этот блок видите только вы. Клиенту уйдёт PDF без себестоимости._\n\n"
    )
    preview = format_kp_text(lead, calc_sale)
    full = header + "━━━━━━━━━━━━━━━━\n" + preview
    if len(full) > 4000:
        full = full[:3950] + "\n…"
    await send_menu(update, context, full, _kp_kb(lead_id))
    return MENU


async def kp_discount_start(update, context) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("kp_discount_", ""))
    except (ValueError, TypeError): return MENU
    context.user_data["kp_lead_id"] = lead_id
    context.user_data["state"] = WAIT_KP_DISCOUNT
    await q.message.reply_text("💬 Введите скидку в % (0–100). Например: 10")
    return WAIT_KP_DISCOUNT


async def kp_discount_value(update, context) -> int:
    if not _is_admin(update): return MENU
    lead_id = context.user_data.pop("kp_lead_id", None)
    if not lead_id: return MENU
    raw = (update.message.text or "").strip().replace(",", ".")
    try: pct = float(raw)
    except ValueError:
        await update.message.reply_text("Введите число 0–100:")
        return WAIT_KP_DISCOUNT
    pct = max(0.0, min(100.0, pct))
    lead = get_lead(lead_id)
    state = _load_state(lead) if lead else {"discount_pct": 0.0}
    state["discount_pct"] = pct
    _save_state(lead_id, state)
    log_action(update.effective_user, f"скидка {pct}% по заявке #{lead_id}", role="admin")
    await update.message.reply_text(f"✅ Скидка {fmt_money(pct)}% установлена.")
    context.user_data["state"] = MENU
    return await show_kp(update, context, lead_id=lead_id)


async def kp_pdf_preview(update, context) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("kp_pdf_", ""))
    except (ValueError, TypeError): return MENU
    lead = get_lead(lead_id)
    if not lead:
        await q.message.reply_text("Заявка не найдена."); return MENU
    state = _load_state(lead)
    calc_sale = calculate_project_cost(lead.get("project_json") or "",
                                       discount_pct=state["discount_pct"], mode="sale")
    try:
        pdf = generate_kp_pdf(lead, calc_sale)
        fname = f"KP_{BRAND_NAME}_{lead_id}.pdf"
        await q.message.reply_document(document=InputFile(pdf, filename=fname),
                                       caption=f"📄 Предпросмотр КП по заявке #{lead_id}")
    except Exception as e:
        logger.exception("kp_pdf: %s", e)
        await q.message.reply_text(f"❌ Ошибка PDF: {e}")
    return MENU


async def kp_send_to_client(update, context) -> int:
    if not _is_admin(update): return MENU
    q = update.callback_query
    await q.answer()
    try: lead_id = int((q.data or "").replace("kp_send_", ""))
    except (ValueError, TypeError): return MENU

    lead = get_lead(lead_id)
    if not lead:
        await q.message.reply_text("Заявка не найдена."); return MENU
    tg_id = lead.get("telegram_id")
    if not tg_id:
        await q.message.reply_text("Нет Telegram ID."); return MENU

    state = _load_state(lead)
    calc_sale = calculate_project_cost(lead.get("project_json") or "",
                                       discount_pct=state["discount_pct"], mode="sale")
    fingerprint_source = json.dumps(
        {"project_json": lead.get("project_json") or "",
         "discount_pct": state.get("discount_pct") or 0,
         "total": calc_sale.get("total")},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()
    if lead.get("status") == LEAD_KP_SENT and state.get("sent_fingerprint") == fingerprint:
        await q.message.reply_text(
            f"ℹ️ КП по заявке #{lead_id} с этими же данными уже отправлено. Повторную отправку не выполняю."
        )
        return MENU

    from services.messaging_svc import claim_template_send, confirm_template_send, release_template_send
    claim_id = None
    sent_to_telegram = False
    try:
        pdf = generate_kp_pdf(lead, calc_sale)
        claim_id = claim_template_send(int(tg_id), f"kp_{fingerprint[:61]}", lead_id=lead_id)
        if claim_id is None:
            await q.message.reply_text(
                f"ℹ️ Отправка КП по заявке #{lead_id} уже выполнялась или выполняется. "
                "Проверьте чат клиента перед повторной отправкой."
            )
            return MENU

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Согласен с ценой. В работу",
                                   callback_data=f"client_accept_{lead_id}")],
            [InlineKeyboardButton("❌ Отказаться", callback_data=f"client_reject_{lead_id}")],
        ])
        fname = f"KP_{BRAND_NAME}.pdf"
        await context.bot.send_document(
            chat_id=int(tg_id),
            document=InputFile(pdf, filename=fname),
            caption=(f"💼 *Коммерческое предложение {BRAND_NAME}*\n\n"
                     + (f"🏷 Скидка {fmt_money(state['discount_pct'])}%\n"
                        if state.get("discount_pct") else "")
                     + f"💰 Итого: *{fmt_money(calc_sale['total'])} BYN*\n\n"
                     "Согласны с ценой?"),
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb,
        )
        sent_to_telegram = True
        confirm_template_send(claim_id)
        from helpers import set_lead_status
        set_lead_status(lead_id, LEAD_KP_SENT,
                        kp_sent_at=now_str(), final_total=calc_sale["total"])
        state["sent_fingerprint"] = fingerprint
        _save_state(lead_id, state)
        log_action(update.effective_user, f"отправил КП клиенту #{lead_id}", role="admin")
        await q.message.reply_text(
            f"✅ КП отправлено клиенту (`{tg_id}`).\nСтатус заявки: КП отправлено.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return MENU
    except NetworkError as e:
        # Telegram мог принять документ, даже если ответ потерялся по сети.
        # Закрываем claim как неопределённый результат: автоповтор опасен.
        if claim_id is not None:
            try:
                confirm_template_send(claim_id)
            except Exception:
                logger.exception("kp_send uncertain claim confirmation %s", lead_id)
        # Если Telegram принял документ, кнопки на нём уже доступны клиенту.
        # Сохраняем статус и fingerprint, чтобы клиент мог подтвердить КП.
        try:
            from helpers import set_lead_status
            set_lead_status(lead_id, LEAD_KP_SENT,
                            kp_sent_at=now_str(), final_total=calc_sale["total"])
            state["sent_fingerprint"] = fingerprint
            _save_state(lead_id, state)
        except Exception:
            logger.exception("kp_send uncertain status persistence %s", lead_id)
        logger.exception("kp_send network result is uncertain: %s", e)
        await q.message.reply_text(
            "⚠️ Telegram не подтвердил результат отправки. КП могло дойти клиенту. "
            "Проверьте чат клиента, повторную отправку пока заблокировал."
        )
        return MENU
    except Exception as e:
        if claim_id is not None and not sent_to_telegram:
            try:
                release_template_send(claim_id)
            except Exception:
                logger.exception("kp_send claim cleanup %s", lead_id)
        logger.exception("kp_send: %s", e)
        await q.message.reply_text(f"❌ Ошибка отправки: {e}")
        return MENU
