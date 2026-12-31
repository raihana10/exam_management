from odoo import api, fields, models


class ExamAvailability(models.TransientModel):
    """Fenêtre de recherche : qui et quelles salles sont libres sur une période ?"""
    _name = 'exam.availability'
    _description = "Recherche de disponibilités"

    session_id = fields.Many2one('exam.session', string="Session")
    slot_id = fields.Many2one(
        'exam.slot', string="Créneau", domain="[('session_id', '=', session_id)]",
    )
    date_start = fields.Datetime(
        string="Début", compute='_compute_dates', store=True, readonly=False,
    )
    date_end = fields.Datetime(
        string="Fin", compute='_compute_dates', store=True, readonly=False,
    )
    min_capacity = fields.Integer(string="Capacité minimale")
    room_ids = fields.Many2many('exam.room', string="Salles libres", compute='_compute_free')
    supervisor_ids = fields.Many2many(
        'exam.supervisor', string="Intervenants libres", compute='_compute_free',
    )

    @api.depends('slot_id')
    def _compute_dates(self):
        for wizard in self:
            wizard.date_start = wizard.slot_id.date_start or wizard.date_start
            wizard.date_end = wizard.slot_id.date_end or wizard.date_end

    @api.depends('date_start', 'date_end', 'min_capacity')
    def _compute_free(self):
        for wizard in self:
            start, end = wizard.date_start, wizard.date_end
            if not start or not end or end <= start:
                wizard.room_ids = False
                wizard.supervisor_ids = False
                continue
            busy = self.env['exam.assignment'].search([
                ('date_start', '<', end), ('date_end', '>', start),
            ])
            rooms = self.env['exam.room'].search([
                ('state', '=', 'available'), ('capacity', '>=', wizard.min_capacity),
            ]) - busy.room_id
            supervisors = self.env['exam.supervisor'].search([]) - busy.supervisor_ids
            wizard.room_ids = rooms.filtered(lambda r: not r._is_unavailable(start, end))
            wizard.supervisor_ids = supervisors.filtered(
                lambda s: not s._is_unavailable(start, end))
