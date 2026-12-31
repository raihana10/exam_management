from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .exam_room import ROOM_TYPES
from .utils import to_local

# Champs dont la modification intéresse les surveillants
WATCHED_FIELDS = {'name', 'date_start', 'duration', 'slot_id', 'instructions'}


class ExamExam(models.Model):
    _name = 'exam.exam'
    _description = "Examen"
    _inherit = ['mail.thread']
    _order = 'date_start, name'

    session_id = fields.Many2one(
        'exam.session', string="Session", required=True, ondelete='cascade', index=True,
    )
    session_state = fields.Selection(related='session_id.state', string="État du planning")
    subject_id = fields.Many2one(
        'exam.subject', string="Matière", required=True, ondelete='restrict',
    )
    name = fields.Char(
        string="Intitulé", compute='_compute_name', store=True, readonly=False,
        required=True, precompute=True, tracking=True,
    )
    code = fields.Char(related='subject_id.code', store=True)
    program_id = fields.Many2one(related='subject_id.program_id', store=True)
    level = fields.Char(related='subject_id.level', store=True)
    semester = fields.Char(related='subject_id.semester', store=True)
    group_ids = fields.Many2many('exam.group', string="Groupes", required=True)
    exam_type = fields.Selection(
        [
            ('normal', "Examen normal"),
            ('retake', "Rattrapage"),
            ('test', "Contrôle"),
            ('other', "Autre"),
        ],
        string="Type", required=True, default='normal',
    )
    responsible_id = fields.Many2one('exam.supervisor', string="Enseignant responsable")
    student_count = fields.Integer(
        string="Effectif", compute='_compute_student_count', store=True, readonly=False,
        help="Calculé à partir des groupes, modifiable.",
    )
    room_type = fields.Selection(ROOM_TYPES, string="Type de salle exigé")
    instructions = fields.Text(string="Consignes aux surveillants", tracking=True)

    slot_id = fields.Many2one(
        'exam.slot', string="Créneau", ondelete='set null',
        domain="[('session_id', '=', session_id)]",
    )
    date_start = fields.Datetime(
        string="Début", compute='_compute_date_start', store=True, readonly=False,
        index=True, tracking=True,
    )
    duration = fields.Float(string="Durée (h)", required=True, default=2.0, tracking=True)
    date_end = fields.Datetime(string="Fin", compute='_compute_date_end', store=True)
    fixed_date = fields.Boolean(
        string="Date fixée",
        help="Si coché, « Tout recalculer » ne change pas la date de cet examen.",
    )
    assignment_ids = fields.One2many('exam.assignment', 'exam_id', string="Salles et surveillants")

    issue_text = fields.Text(string="Problèmes détectés", compute='_compute_issues')
    issue_count = fields.Integer(string="Problèmes", compute='_compute_issues')

    _duration_check = models.Constraint(
        'CHECK(duration > 0)', "La durée doit être supérieure à zéro.",
    )
    _student_count_check = models.Constraint(
        'CHECK(student_count >= 0)', "L'effectif ne peut pas être négatif.",
    )

    # ------------------------------------------------------------------
    # Champs calculés
    # ------------------------------------------------------------------
    @api.depends('subject_id')
    def _compute_name(self):
        for exam in self:
            exam.name = exam.subject_id.name or exam.name

    @api.depends('group_ids', 'group_ids.size')
    def _compute_student_count(self):
        for exam in self:
            exam.student_count = sum(exam.group_ids.mapped('size'))

    @api.depends('slot_id', 'slot_id.date_start')
    def _compute_date_start(self):
        for exam in self:
            exam.date_start = exam.slot_id.date_start or exam.date_start

    @api.depends('date_start', 'duration')
    def _compute_date_end(self):
        for exam in self:
            exam.date_end = (
                exam.date_start + timedelta(hours=exam.duration) if exam.date_start else False
            )

    @api.depends(
        'date_start', 'date_end', 'student_count', 'group_ids', 'room_type',
        'assignment_ids.room_id', 'assignment_ids.student_count', 'assignment_ids.supervisor_ids',
    )
    def _compute_issues(self):
        for exam in self:
            # Pendant la saisie, on affiche l'état du dernier enregistrement.
            saved = exam._origin
            issues = saved._get_hard_conflicts() + saved._get_rule_issues() if saved else []
            exam.issue_text = '\n'.join("• " + issue for issue in issues)
            exam.issue_count = len(issues)

    # ------------------------------------------------------------------
    # Détection des conflits
    # ------------------------------------------------------------------
    def _get_hard_conflicts(self):
        """Conflits interdits : ils bloquent l'enregistrement."""
        self.ensure_one()
        if not self.date_start:
            return []
        start, end = self.date_start, self.date_end
        issues = []
        if self.slot_id and end > self.slot_id.date_end:
            issues.append("l'épreuve dépasse la fin du créneau.")

        # Deux périodes se chevauchent si : début1 < fin2 ET fin1 > début2
        others = self.search([
            ('id', '!=', self.id), ('date_start', '<', end), ('date_end', '>', start),
        ])
        for other in others:
            for group in self.group_ids & other.group_ids:
                issues.append("le groupe %s passe déjà « %s » à ce moment." % (group.name, other.name))

        seen = self.env['exam.supervisor']
        for assignment in self.assignment_ids:
            room = assignment.room_id
            if assignment.student_count > room.capacity:
                issues.append("%s : %d étudiants pour %d places." % (
                    room.name, assignment.student_count, room.capacity))
            if room.state != 'available' or not room.active:
                issues.append("%s est déclarée indisponible." % room.name)
            elif room._is_unavailable(start, end):
                issues.append("%s est indisponible sur cette période." % room.name)
            for other in others:
                if room in other.assignment_ids.room_id:
                    issues.append("%s est déjà occupée par « %s »." % (room.name, other.name))

            # active_test=False : on veut voir aussi les intervenants devenus inactifs
            for supervisor in assignment.with_context(active_test=False).supervisor_ids:
                if supervisor in seen:
                    issues.append("%s est affecté à deux salles en même temps." % supervisor.name)
                seen |= supervisor
                if not supervisor.active:
                    issues.append("%s est inactif." % supervisor.name)
                if supervisor._is_unavailable(start, end):
                    issues.append("%s est indisponible sur cette période." % supervisor.name)
                for other in others:
                    if supervisor in other.assignment_ids.supervisor_ids:
                        issues.append("%s surveille déjà « %s »." % (supervisor.name, other.name))
        return issues

    def _get_rule_issues(self):
        """Règles paramétrables : signalées, et exigées à la validation."""
        self.ensure_one()
        session = self.session_id
        issues = []
        if not self.date_start:
            return ["date non définie."]
        day = to_local(self, self.date_start).date()
        if not session.date_start <= day <= session.date_end:
            issues.append("la date est en dehors de la session.")
        if not self.assignment_ids:
            return issues + ["aucune salle affectée."]
        placed = sum(self.assignment_ids.mapped('student_count'))
        if placed != self.student_count:
            issues.append("%d étudiants placés sur %d." % (placed, self.student_count))

        rest = timedelta(minutes=session.rest_minutes)
        for assignment in self.assignment_ids:
            room = assignment.room_id
            count = len(assignment.supervisor_ids)
            if self.room_type and room.room_type != self.room_type:
                issues.append("%s n'est pas du type de salle exigé." % room.name)
            if count < session.min_supervisors:
                issues.append("%s : %d surveillant(s), minimum %d." % (
                    room.name, count, session.min_supervisors))
            if count > session.max_supervisors:
                issues.append("%s : %d surveillants, maximum %d." % (
                    room.name, count, session.max_supervisors))
            for supervisor in assignment.supervisor_ids:
                if session.exclude_responsible and supervisor == self.responsible_id:
                    issues.append("%s est responsable de l'épreuve." % supervisor.name)
                duties = supervisor.assignment_ids.filtered('date_start')
                same_day = duties.filtered(
                    lambda a: to_local(self, a.date_start).date() == day)
                if len(same_day) > supervisor.max_per_day:
                    issues.append("%s : %d surveillances ce jour, maximum %d." % (
                        supervisor.name, len(same_day), supervisor.max_per_day))
                in_session = duties.filtered(lambda a: a.session_id == session)
                if len(in_session) > supervisor.max_per_session:
                    issues.append("%s : %d surveillances dans la session, maximum %d." % (
                        supervisor.name, len(in_session), supervisor.max_per_session))
                others = duties.filtered(lambda a: a.exam_id != self)
                if any(
                    self.date_end <= a.date_start < self.date_end + rest
                    or a.date_end <= self.date_start < a.date_end + rest
                    for a in others
                ):
                    issues.append("%s : repos insuffisant (%d min exigées)." % (
                        supervisor.name, session.rest_minutes))
        return issues

    @api.constrains('date_start', 'duration', 'slot_id', 'group_ids')
    def _check_conflicts(self):
        for exam in self:
            conflicts = exam._get_hard_conflicts()
            if conflicts:
                raise ValidationError("Conflit pour « %s » :\n%s" % (
                    exam.name, '\n'.join("• " + conflict for conflict in conflicts)))

    @api.constrains('slot_id', 'session_id')
    def _check_slot_session(self):
        for exam in self:
            if exam.slot_id and exam.slot_id.session_id != exam.session_id:
                raise ValidationError("Le créneau appartient à une autre session.")

    # ------------------------------------------------------------------
    # Suivi des modifications après validation
    # ------------------------------------------------------------------
    def write(self, vals):
        # Une date saisie à la main détache l'examen de son créneau.
        if vals.get('date_start') and 'slot_id' not in vals:
            new_start = fields.Datetime.to_datetime(vals['date_start'])
            moved = self.filtered(lambda e: e.slot_id and e.slot_id.date_start != new_start)
            if moved and len(self) > 1:
                return all([exam.write(vals) for exam in self])
            if moved:
                vals = {**vals, 'slot_id': False}
        result = super().write(vals)
        if WATCHED_FIELDS & vals.keys():
            for exam in self:
                exam.session_id._mark_changed(exam.assignment_ids.supervisor_ids)
        return result

    def unlink(self):
        for exam in self:
            exam.session_id._mark_changed(exam.assignment_ids.supervisor_ids)
        return super().unlink()
