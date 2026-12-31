from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ExamAssignment(models.Model):
    """Une ligne = un examen dans une salle avec ses surveillants."""
    _name = 'exam.assignment'
    _description = "Affectation salle et surveillants"
    _order = 'date_start, room_id'

    exam_id = fields.Many2one(
        'exam.exam', string="Examen", required=True, ondelete='cascade', index=True,
    )
    room_id = fields.Many2one(
        'exam.room', string="Salle", required=True, ondelete='restrict', index=True,
    )
    student_count = fields.Integer(string="Étudiants", required=True)
    supervisor_ids = fields.Many2many(
        'exam.supervisor', 'exam_assignment_supervisor_rel', 'assignment_id', 'supervisor_id',
        string="Surveillants",
    )
    session_id = fields.Many2one(related='exam_id.session_id', store=True, index=True)
    session_state = fields.Selection(related='exam_id.session_id.state', string="État du planning")
    date_start = fields.Datetime(related='exam_id.date_start', store=True)
    date_end = fields.Datetime(related='exam_id.date_end', store=True)
    instructions = fields.Text(related='exam_id.instructions')

    _room_unique = models.Constraint(
        'unique(exam_id, room_id)', "Cette salle est déjà affectée à cet examen.",
    )
    _count_positive = models.Constraint(
        'CHECK(student_count > 0)', "Le nombre d'étudiants dans la salle doit être positif.",
    )

    @api.depends('exam_id.name', 'room_id.name')
    def _compute_display_name(self):
        for assignment in self:
            assignment.display_name = "%s – %s" % (
                assignment.exam_id.name or '', assignment.room_id.name or '',
            )

    @api.onchange('room_id')
    def _onchange_room_id(self):
        """Propose le nombre d'étudiants encore à placer."""
        if self.room_id and not self.student_count:
            placed = sum((self.exam_id.assignment_ids - self).mapped('student_count'))
            remaining = max(self.exam_id.student_count - placed, 0)
            self.student_count = min(remaining, self.room_id.capacity)

    @api.constrains('exam_id', 'room_id', 'student_count', 'supervisor_ids')
    def _check_conflicts(self):
        for exam in self.exam_id:
            conflicts = exam._get_hard_conflicts()
            if conflicts:
                raise ValidationError("Conflit pour « %s » :\n%s" % (
                    exam.name, '\n'.join("• " + conflict for conflict in conflicts)))

    # Toute modification après validation est tracée et signalée.
    def _log_change(self, action, supervisors):
        self.ensure_one()
        if self.exam_id.session_id.state == 'draft':
            return
        self.exam_id.session_id._mark_changed(supervisors)
        self.exam_id.message_post(body="Affectation %s : %s, %d étudiants, surveillants : %s" % (
            action, self.room_id.name, self.student_count,
            ', '.join(self.supervisor_ids.mapped('name')) or "aucun",
        ))

    @api.model_create_multi
    def create(self, vals_list):
        assignments = super().create(vals_list)
        for assignment in assignments:
            assignment._log_change("ajoutée", assignment.supervisor_ids)
        return assignments

    def write(self, vals):
        before = {assignment.id: assignment.supervisor_ids for assignment in self}
        result = super().write(vals)
        if {'room_id', 'supervisor_ids', 'student_count', 'exam_id'} & vals.keys():
            for assignment in self:
                assignment._log_change(
                    "modifiée", before[assignment.id] | assignment.supervisor_ids)
        return result

    def unlink(self):
        for assignment in self:
            assignment._log_change("supprimée", assignment.supervisor_ids)
        return super().unlink()
