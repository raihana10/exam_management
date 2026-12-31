from odoo import api, fields, models
from odoo.exceptions import ValidationError

ROOM_TYPES = [
    ('classroom', "Salle classique"),
    ('amphitheater', "Amphithéâtre"),
    ('lab', "Laboratoire informatique"),
    ('other', "Autre"),
]


class ExamRoom(models.Model):
    _name = 'exam.room'
    _description = "Salle d'examen"
    _order = 'code'

    name = fields.Char(string="Nom de la salle", required=True)
    code = fields.Char(string="Code", required=True, copy=False)
    capacity = fields.Integer(string="Capacité", required=True, default=30)
    room_type = fields.Selection(
        ROOM_TYPES,
        string="Type",
        required=True,
        default='classroom',
    )
    state = fields.Selection(
        [('available', "Disponible"), ('unavailable', "Indisponible")],
        string="État",
        required=True,
        default='available',
    )
    active = fields.Boolean(string="Actif", default=True)
    unavailability_ids = fields.One2many(
        'exam.room.unavailability', 'room_id', string="Périodes d'indisponibilité",
    )
    assignment_ids = fields.One2many('exam.assignment', 'room_id', string="Examens affectés")

    # Contraintes vérifiées directement par PostgreSQL
    _code_unique = models.Constraint(
        'unique(code)',
        "Ce code de salle existe déjà.",
    )
    _capacity_positive = models.Constraint(
        'CHECK(capacity > 0)',
        "La capacité doit être supérieure à zéro.",
    )

    def _is_unavailable(self, start, end):
        """Vrai si une indisponibilité chevauche la période [start, end]."""
        self.ensure_one()
        return any(
            period.date_start < end and period.date_end > start
            for period in self.unavailability_ids
        )


class ExamRoomUnavailability(models.Model):
    _name = 'exam.room.unavailability'
    _description = "Indisponibilité d'une salle"
    _order = 'date_start desc'

    room_id = fields.Many2one(
        'exam.room', string="Salle", required=True, ondelete='cascade', index=True,
    )
    date_start = fields.Datetime(string="Début", required=True)
    date_end = fields.Datetime(string="Fin", required=True)
    reason = fields.Char(string="Motif")

    # Contrainte vérifiée en Python à chaque enregistrement
    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for record in self:
            if record.date_end <= record.date_start:
                raise ValidationError("La date de fin doit être après la date de début.")
