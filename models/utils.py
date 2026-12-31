"""Petites fonctions partagées par plusieurs modèles."""
from odoo import fields


def to_local(record, value):
    """Odoo enregistre les dates en UTC : on les convertit à l'heure locale."""
    return fields.Datetime.context_timestamp(record, value)


def format_day(record, value):
    return to_local(record, value).strftime('%d/%m/%Y') if value else ''


def format_hours(record, start, end):
    if not start or not end:
        return ''
    return "%s – %s" % (
        to_local(record, start).strftime('%H:%M'), to_local(record, end).strftime('%H:%M'),
    )
