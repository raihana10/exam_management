from collections import Counter
from datetime import UTC, datetime, time, timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from .planner import plan_exams
from .utils import format_day, format_hours, to_local


class ExamSession(models.Model):
    _name = 'exam.session'
    _description = "Session d'examens"
    _inherit = ['mail.thread']
    _order = 'date_start desc'

    name = fields.Char(string="Session", required=True, tracking=True)
    semester = fields.Char(string="Semestre")
    date_start = fields.Date(string="Du", required=True, tracking=True)
    date_end = fields.Date(string="Au", required=True, tracking=True)
    user_id = fields.Many2one(
        'res.users', string="Responsable", required=True,
        default=lambda self: self.env.user, tracking=True,
    )
    state = fields.Selection(
        [('draft', "En préparation"), ('validated', "Validé"), ('published', "Diffusé")],
        string="État", default='draft', required=True, copy=False, tracking=True,
    )
    slot_ids = fields.One2many('exam.slot', 'session_id', string="Créneaux")
    exam_ids = fields.One2many('exam.exam', 'session_id', string="Examens")
    exam_count = fields.Integer(string="Nombre d'examens", compute='_compute_exam_count')
    notification_ids = fields.One2many(
        'exam.notification', 'session_id', string="Notifications",
    )
    pending_supervisor_ids = fields.Many2many(
        'exam.supervisor', 'exam_session_pending_supervisor_rel',
        string="Intervenants à prévenir", copy=False,
        help="Intervenants touchés par une modification et pas encore prévenus.",
    )
    proposal_report = fields.Text(
        string="Résultat de l'affectation automatique", readonly=True, copy=False,
    )

    # Génération des créneaux
    morning_start = fields.Float(string="Début du matin", default=9.0)
    afternoon_start = fields.Float(string="Début de l'après-midi", default=14.0)
    slot_duration = fields.Float(string="Durée d'un créneau (h)", default=2.0)

    # Règles paramétrables
    min_supervisors = fields.Integer(string="Surveillants min. par salle", default=2, required=True)
    max_supervisors = fields.Integer(string="Surveillants max. par salle", default=4, required=True)
    rest_minutes = fields.Integer(
        string="Repos entre deux surveillances (min)", default=30, required=True,
    )
    exclude_responsible = fields.Boolean(
        string="Le responsable ne surveille pas son épreuve", default=False,
    )

    _dates_check = models.Constraint(
        'CHECK(date_end >= date_start)',
        "La fin de la session doit être après son début.",
    )
    _rules_check = models.Constraint(
        'CHECK(min_supervisors >= 1 AND max_supervisors >= min_supervisors AND rest_minutes >= 0)',
        "Règles incohérentes : vérifiez le minimum, le maximum et le temps de repos.",
    )

    @api.depends('exam_ids')
    def _compute_exam_count(self):
        for session in self:
            session.exam_count = len(session.exam_ids)

    # ------------------------------------------------------------------
    # Créneaux
    # ------------------------------------------------------------------
    def action_generate_slots(self):
        """Crée un créneau le matin et un l'après-midi, sauf le dimanche."""
        self.ensure_one()
        self._check_draft()
        if self.slot_duration <= 0:
            raise UserError("La durée d'un créneau doit être supérieure à zéro.")
        existing = {(slot.date_start, slot.date_end) for slot in self.slot_ids}
        vals_list = []
        day = self.date_start
        while day <= self.date_end:
            if day.weekday() != 6:
                for hour in (self.morning_start, self.afternoon_start):
                    local = datetime.combine(day, time(), tzinfo=self.env.tz)
                    local = local.replace(hour=int(hour), minute=round(hour % 1 * 60))
                    start = local.astimezone(UTC).replace(tzinfo=None)
                    end = start + timedelta(hours=self.slot_duration)
                    if (start, end) not in existing:
                        vals_list.append({
                            'session_id': self.id, 'date_start': start, 'date_end': end,
                        })
            day += timedelta(days=1)
        self.env['exam.slot'].create(vals_list)

    # ------------------------------------------------------------------
    # Affectation automatique
    # ------------------------------------------------------------------
    def action_propose_missing(self):
        self._auto_assign(reset=False)

    def action_propose_all(self):
        self._auto_assign(reset=True)

    def _auto_assign(self, reset):
        """Prépare les données, appelle l'algorithme, puis enregistre la proposition.

        La session reste « En préparation » : rien n'est diffusé.
        """
        self.ensure_one()
        self._check_draft()
        if not self.exam_ids:
            raise UserError("Ajoutez d'abord des examens à la session.")
        if reset:
            self.exam_ids.assignment_ids.unlink()
            self.exam_ids.filtered(lambda exam: not exam.fixed_date).write({
                'slot_id': False, 'date_start': False,
            })
        # Des salles sans date ne servent à rien : on les recalcule.
        self.exam_ids.filtered(lambda exam: not exam.date_start).assignment_ids.unlink()

        todo = self.exam_ids.filtered(lambda exam: (
            not exam.date_start
            or not exam.assignment_ids
            or any(len(a.supervisor_ids) < self.min_supervisors for a in exam.assignment_ids)
        ))
        if not todo:
            self.proposal_report = "Tous les examens ont déjà une date, une salle et des surveillants."
            return

        results, messages = plan_exams(**self._prepare_planner_data(todo))
        for exam in todo:
            result = results.get(exam.id)
            if not result:
                continue
            if not exam.date_start:
                exam.write({'slot_id': result['slot_id'], 'date_start': result['start']})
            for room_id, count, supervisor_ids in result['rooms']:
                assignment = exam.assignment_ids.filtered(lambda a, r=room_id: a.room_id.id == r)
                vals = {'supervisor_ids': [(6, 0, supervisor_ids)]}
                if assignment:
                    assignment.write(vals)
                else:
                    self.env['exam.assignment'].create({
                        **vals, 'exam_id': exam.id, 'room_id': room_id, 'student_count': count,
                    })
        lines = ["%d examen(s) traité(s), %d placé(s)." % (len(todo), len(results))]
        lines += ["• " + message for message in messages] or ["Toutes les contraintes sont respectées."]
        self.proposal_report = '\n'.join(lines)

    def _prepare_planner_data(self, todo):
        """Transforme les enregistrements Odoo en données simples pour planner.py."""
        rooms = {
            room.id: {
                'capacity': room.capacity,
                'type': room.room_type,
                'busy': [(u.date_start, u.date_end) for u in room.unavailability_ids],
            }
            for room in self.env['exam.room'].search([('state', '=', 'available')])
        }
        supervisors = {
            supervisor.id: {
                'off': [(u.date_start, u.date_end) for u in supervisor.unavailability_ids],
                'duties': [],
                'days': Counter(),
                'load': 0,
                'max_day': supervisor.max_per_day,
                'max_session': supervisor.max_per_session,
            }
            for supervisor in self.env['exam.supervisor'].search([])
        }
        # Ce qui est déjà planifié, y compris dans les autres sessions
        group_busy = {}
        for exam in self.env['exam.exam'].search([
            ('date_start', '!=', False), ('id', 'not in', todo.ids),
        ]):
            period = (exam.date_start, exam.date_end)
            for group in exam.group_ids:
                group_busy.setdefault(group.id, []).append(period)
            for assignment in exam.assignment_ids:
                if assignment.room_id.id in rooms:
                    rooms[assignment.room_id.id]['busy'].append(period)
                for supervisor in assignment.supervisor_ids:
                    data = supervisors.get(supervisor.id)
                    if data:
                        data['duties'].append(period)
                        data['days'][to_local(self, exam.date_start).date()] += 1
                        data['load'] += exam.session_id == self
        exams = [
            {
                'id': exam.id,
                'name': exam.name,
                'count': exam.student_count,
                'duration': timedelta(hours=exam.duration),
                'groups': exam.group_ids.ids,
                'room_type': exam.room_type,
                'excluded': exam.responsible_id.ids if self.exclude_responsible else [],
                'start': exam.date_start or None,
                'kept_rooms': [
                    (a.room_id.id, a.student_count, a.supervisor_ids.ids)
                    for a in exam.assignment_ids
                ],
            }
            for exam in todo
        ]
        return {
            'exams': exams,
            'rooms': rooms,
            'supervisors': supervisors,
            'slots': [(slot.id, slot.date_start, slot.date_end) for slot in self.slot_ids],
            'group_busy': group_busy,
            'min_supervisors': self.min_supervisors,
            'rest': timedelta(minutes=self.rest_minutes),
            'day_of': lambda value: to_local(self, value).date(),
        }

    # ------------------------------------------------------------------
    # Contrôle, validation, diffusion
    # ------------------------------------------------------------------
    def _check_draft(self):
        if self.state != 'draft':
            raise UserError("Remettez d'abord la session en préparation.")

    def _get_issues(self):
        self.ensure_one()
        return [
            "%s : %s" % (exam.name, issue)
            for exam in self.exam_ids
            for issue in exam._get_hard_conflicts() + exam._get_rule_issues()
        ]

    def action_check(self):
        self.ensure_one()
        issues = self._get_issues()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': "Contrôle du planning",
                'message': "%d problème(s) : consultez la liste des examens." % len(issues)
                           if issues else "Aucun conflit détecté.",
                'type': 'warning' if issues else 'success',
                'sticky': False,
            },
        }

    def action_validate(self):
        for session in self:
            session._check_draft()
            if not session.exam_ids:
                raise UserError("Impossible de valider une session sans examen.")
            issues = session._get_issues()
            if issues:
                text = '\n'.join("• " + issue for issue in issues[:20])
                if len(issues) > 20:
                    text += "\n… et %d autre(s)." % (len(issues) - 20)
                raise UserError("Le planning ne peut pas être validé :\n" + text)
            session.state = 'validated'

    def action_publish(self):
        for session in self:
            if session.state != 'validated':
                raise UserError("Validez le planning avant de le diffuser.")
            session.state = 'published'
            # On prévient aussi ceux qui avaient été notifiés puis retirés.
            supervisors = (
                session.exam_ids.assignment_ids.supervisor_ids
                | session.notification_ids.supervisor_id
            )
            session._notify_supervisors(supervisors)

    def action_reset_draft(self):
        self.write({'state': 'draft'})

    def action_notify_pending(self):
        for session in self:
            if session.state != 'published':
                raise UserError("Le planning n'est pas encore diffusé.")
            session._notify_supervisors(session.pending_supervisor_ids)

    def _mark_changed(self, supervisors):
        """Mémorise les intervenants touchés par une modification après validation."""
        for session in self:
            if session.state != 'draft' and supervisors:
                session.pending_supervisor_ids = [(4, sup.id) for sup in supervisors]

    def _notify_supervisors(self, supervisors):
        self.ensure_one()
        notifications = self.env['exam.notification']
        for supervisor in supervisors:
            already = self.notification_ids.filtered(lambda n, s=supervisor: n.supervisor_id == s)
            notifications |= self.env['exam.notification'].create({
                'session_id': self.id,
                'supervisor_id': supervisor.id,
                'notification_type': 'update' if already else 'initial',
            })
        self.pending_supervisor_ids = [(5, 0, 0)]
        notifications._send()  # en dernier : un e-mail envoyé ne s'annule pas

    @api.model
    def _cron_notify_pending(self):
        """Tâche planifiée : envoie les mises à jour en attente."""
        sessions = self.search([
            ('state', '=', 'published'), ('pending_supervisor_ids', '!=', False),
        ])
        for session in sessions:
            session._notify_supervisors(session.pending_supervisor_ids)

    # ------------------------------------------------------------------
    # Navigation et PDF
    # ------------------------------------------------------------------
    def action_open_exams(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('exam_management.exam_exam_action')
        action['domain'] = [('session_id', '=', self.id)]
        action['context'] = {'default_session_id': self.id}
        return action

    def _get_planning_lines(self):
        """Lignes du PDF général, triées par date."""
        self.ensure_one()
        lines = []
        for exam in self.exam_ids.filtered('date_start').sorted(lambda e: (e.date_start, e.name)):
            common = {
                'day': format_day(exam, exam.date_start),
                'hours': format_hours(exam, exam.date_start, exam.date_end),
                'exam': exam.name,
                'program': "%s / %s" % (exam.program_id.code, exam.level),
                'groups': ', '.join(exam.group_ids.mapped('name')),
            }
            if not exam.assignment_ids:
                lines.append({**common, 'room': '', 'supervisors': ''})
            for assignment in exam.assignment_ids:
                lines.append({
                    **common,
                    'room': assignment.room_id.name,
                    'supervisors': ', '.join(assignment.supervisor_ids.mapped('name')),
                })
        return lines


class ExamSlot(models.Model):
    _name = 'exam.slot'
    _description = "Créneau horaire"
    _order = 'date_start'

    session_id = fields.Many2one(
        'exam.session', string="Session", required=True, ondelete='cascade', index=True,
    )
    date_start = fields.Datetime(string="Début", required=True)
    date_end = fields.Datetime(string="Fin", required=True)

    _dates_check = models.Constraint(
        'CHECK(date_end > date_start)', "La fin du créneau doit être après son début.",
    )

    @api.depends('date_start', 'date_end')
    def _compute_display_name(self):
        for slot in self:
            slot.display_name = "%s %s" % (
                format_day(slot, slot.date_start),
                format_hours(slot, slot.date_start, slot.date_end),
            )

    @api.constrains('date_start', 'date_end', 'session_id')
    def _check_in_session(self):
        for slot in self:
            session = slot.session_id
            first = to_local(slot, slot.date_start).date()
            last = to_local(slot, slot.date_end).date()
            if first < session.date_start or last > session.date_end:
                raise ValidationError("Le créneau doit être dans la période de la session.")

    def write(self, vals):
        result = super().write(vals)
        if 'date_start' in vals or 'date_end' in vals:
            # Déplacer un créneau déplace ses examens : on revérifie et on signale.
            exams = self.env['exam.exam'].search([('slot_id', 'in', self.ids)])
            exams._check_conflicts()
            for exam in exams:
                exam.session_id._mark_changed(exam.assignment_ids.supervisor_ids)
        return result
