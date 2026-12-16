"""Read-only advice on new cards. These limits are heuristics, not FSRS estimates."""
from statistics import median


def recommend(col, daily: int, retention: int) -> dict:
    """Use the current Anki day and the preceding 13 days, across all study sets."""
    today = col.sched.today
    cutoff = col.sched.day_cutoff * 1000
    overdue, due = col.db.first("""
        select count(case when due < ? then 1 end), count(*)
        from cards where queue=2 and due<=?
    """, today, today)
    # Learning steps never enter the recall rate. First exposures only tell us
    # whether the learner actually uses the current allowance for new cards.
    rows = col.db.all("""
        select cast((?-id-1)/86400000 as integer),
               sum(type=1), sum(type=1 and ease>1),
               count(distinct case when type=0 and lastIvl=0 then cid end)
        from revlog
        where id>=? and id<? and ease between 1 and 4
          and (type=1 or (type=0 and lastIvl=0))
        group by 1
    """, cutoff, cutoff - 14 * 86_400_000, cutoff)
    days = [(ago, total, right, new) for ago, total, right, new in rows if total]
    reviews = sum(total for _, total, _, _ in days)
    right = sum(correct for _, _, correct, _ in days)
    accuracy = (right * 100 + reviews // 2) // reviews if reviews else None

    def advice(limit, reason):
        return dict(suggested=limit, reason=reason, accuracy=accuracy, reviews=reviews,
                    overdue=overdue, due=due)

    if daily == 0:
        return advice(0, "Новые карточки на паузе. Продолжай повторять знакомые.")

    # Today's session may have just started. A median of completed study days
    # resists both a single catch-up marathon and very short sessions.
    completed = [total for ago, total, _, _ in days if ago]
    pace = int(median(completed)) if len(days) >= 3 else 0
    enough = reviews >= 50 and len(days) >= 3
    full_day_behind = overdue >= max(10, pace)
    behind = overdue >= max(5, (pace + 2) // 3)
    struggling = enough and right * 100 <= (retention - 5) * reviews
    if behind or struggling:
        # Use an absolute ceiling, so accepting the suggestion doesn't trigger
        # another cut on the next view of the same history.
        ceiling = max(1, pace // (10 if full_day_behind else 5))
        limit = min(daily, ceiling)
        if behind:
            why = f"Просрочено {overdue}."
            if pace:
                why += f" Обычно за день ты успеваешь повторить {pace}."
        else:
            why = f"За 14 дней удалось вспомнить {accuracy}% при цели {retention}%."
        action = f"Снизь лимит до {limit}." if limit < daily else f"Пока оставь лимит {daily}."
        return advice(limit, f"{why} {action}")

    if not enough:
        return advice(daily, f"Пока оставь лимит {daily}. Для оценки нужно хотя бы 50 повторений за 3 разных дня.")

    # Require evidence from both weeks and a sustained intake of new cards.
    # One more card is a small trial, never a change to the deck configuration.
    recent = [(total, correct) for ago, total, correct, _ in days if ago < 7]
    # Older days may reflect a different setting (e.g. before an import).
    # Match the current limit itself, not a once much higher allowance.
    at_limit = [ago for ago, _, _, new in days if ago and new == daily]
    if (daily < 100 and not overdue and due <= pace and reviews >= 100 and len(days) >= 7
            and 3 <= len(recent) <= len(days) - 3
            and right * 100 >= (retention + 3) * reviews
            and sum(ok for _, ok in recent) * 100 >= retention * sum(n for n, _ in recent)
            and len(at_limit) >= 5 and sum(ago < 7 for ago in at_limit) >= 3):
        return advice(daily + 1, f"За 14 дней удалось вспомнить {accuracy}% при цели {retention}%. "
                      f"Просрочек нет. Можно попробовать лимит {daily + 1}.")

    if overdue:
        return advice(daily, f"Просрочено {overdue}. Пока оставь лимит {daily} и начни с повторений.")
    return advice(daily, f"За 14 дней удалось вспомнить {accuracy}% при цели {retention}%. "
                  f"Оставь лимит {daily}.")
