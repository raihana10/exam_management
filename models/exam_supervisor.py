from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import email_normalize

from .utils import format_day, format_hours


class ExamSupervisor(models.Model):
    _name = 'exam.supervisor'
    _description = "Intervenant / surveillant"
    _order = 'last_name, first_name'

    last_name = fields.Char(string="Nom", required=True)
    first_name = fields.Char(string="Prénom", required=True)
    # Champ calculé : Odoo l'utilise pour afficher l'intervenant partout
    name = fields.Char(string="Nom complet", compute='_compute_name', store=True)
    matricule = fields.Char(string="Matricule", required=True, copy=False)
    email = fields.Char(string="E-mail professionnel", required=True)
    department = fields.Char(string="Département / service")
    supervisor_type = fields.Selection(
        [
            ('permanent', "Enseignant permanent"),
            ('temporary', "Vacataire"),
            ('administrative', "Personnel administratif"),
            ('other', "Autre"),
        ],
        string="Type d'intervenant",
        required=True,
        default='permanent',
    )
    user_id = fields.Many2one(
        'res.users', string="Utilisateur Odoo", copy=False,
        domain=[('share', '=', False)],
        help="Compte Odoo de l'intervenant : il pourra consulter sa propre fiche.",
    )
    max_per_day = fields.Integer(
        string="Surveillances max. par jour", required=True, default=2,
    )
    max_per_session = fields.Integer(
        string="Surveillances max. par session", required=True, default=10,
    )
    active = fields.Boolean(string="Actif", default=True)
    unavailability_ids = fields.One2many(
        'exam.supervisor.unavailability', 'supervisor_id',
        string="Périodes d'indisponibilité",
    )
    assignment_ids = fields.Many2many(
        'exam.assignment', 'exam_assignment_supervisor_rel', 'supervisor_id', 'assignment_id',
        string="Historique des surveillances", readonly=True, copy=False,
    )
    assignment_count = fields.Integer(
        string="Nombre de surveillances", compute='_compute_assignment_count',
    )

    can_edit = fields.Boolean(compute='_compute_can_edit')

    _matricule_unique = models.Constraint(
        'unique(matricule)',
        "Ce matricule existe déjà.",
    )
    _user_unique = models.Constraint(
        'unique(user_id)',
        "Ce compte Odoo est déjà lié à un autre intervenant.",
    )
    _max_positive = models.Constraint(
        'CHECK(max_per_day > 0 AND max_per_session > 0)',
        "Le nombre maximal de surveillances doit être supérieur à zéro.",
    )

    @api.depends('last_name', 'first_name')
    def _compute_name(self):
        for supervisor in self:
            supervisor.name = ' '.join(
                part for part in (supervisor.last_name, supervisor.first_name) if part
            )

    @api.depends('assignment_ids')
    def _compute_assignment_count(self):
        for supervisor in self:
            supervisor.assignment_count = len(supervisor.assignment_ids)

    @api.depends_context('uid')
    def _compute_can_edit(self):
        """Vrai pour le responsable : les autres champs de la fiche sont modifiables."""
        self.can_edit = self.env.user.has_group('exam_management.group_exam_manager')

    def write(self, vals):
        """Un intervenant ne peut modifier que ses indisponibilités sur sa fiche."""
        is_manager = self.env.su or self.env.user.has_group('exam_management.group_exam_manager')
        if not is_manager and set(vals) - {'unavailability_ids'}:
            raise AccessError("Vous pouvez modifier seulement vos indisponibilités.")
        return super().write(vals)

    def _is_unavailable(self, start, end):
        """Vrai si une indisponibilité chevauche la période [start, end]."""
        self.ensure_one()
        return any(
            period.date_start < end and period.date_end > start
            for period in self.unavailability_ids
        )

    def _get_planning_lines(self):
        """Lignes du planning individuel (e-mail et PDF), plannings diffusés seulement.

        Le contexte « exam_session_id » limite le résultat à une session.
        """
        self.ensure_one()
        assignments = self.assignment_ids.filtered(
            lambda a: a.date_start and a.session_id.state == 'published')
        session_id = self.env.context.get('exam_session_id')
        if session_id:
            assignments = assignments.filtered(lambda a: a.session_id.id == session_id)
        return [
            {
                'session': a.session_id.name,
                'day': format_day(a, a.date_start),
                'hours': format_hours(a, a.date_start, a.date_end),
                'exam': a.exam_id.name,
                'room': a.room_id.name,
                'instructions': a.instructions or '',
            }
            for a in assignments.sorted('date_start')
        ]

    @api.constrains('email')
    def _check_email(self):
        for supervisor in self:
            if not email_normalize(supervisor.email):
                raise ValidationError("L'adresse e-mail n'est pas valide.")


class ExamSupervisorUnavailability(models.Model):
    _name = 'exam.supervisor.unavailability'
    _description = "Indisponibilité d'un intervenant"
    _order = 'date_start desc'

    supervisor_id = fields.Many2one(
        'exam.supervisor', string="Intervenant", required=True,
        ondelete='cascade', index=True,
    )
    date_start = fields.Datetime(string="Début", required=True)
    date_end = fields.Datetime(string="Fin", required=True)
    reason = fields.Char(string="Motif")

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for record in self:
            if record.date_end <= record.date_start:
                raise ValidationError("La date de fin doit être après la date de début.")

    @api.constrains('supervisor_id', 'date_start', 'date_end')
    def _check_own_period(self):
        """L'intervenant ne déclare que pour lui-même, hors surveillances déjà validées."""
        if self.env.user.has_group('exam_management.group_exam_manager'):
            return
        for record in self:
            if record.supervisor_id.sudo().user_id != self.env.user:
                raise ValidationError("Vous pouvez déclarer seulement vos propres indisponibilités.")
            if self.env['exam.assignment'].sudo().search_count([
                ('supervisor_ids', 'in', record.supervisor_id.ids),
                ('session_id.state', '!=', 'draft'),
                ('date_start', '<', record.date_end),
                ('date_end', '>', record.date_start),
            ]):
                raise ValidationError(
                    "Vous avez déjà une surveillance prévue sur cette période. "
                    "Contactez le responsable des examens.")