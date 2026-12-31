import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ExamNotification(models.Model):
    """Trace de chaque envoi : qui, quand, pourquoi, et avec quel résultat."""
    _name = 'exam.notification'
    _description = "Notification de planning"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    session_id = fields.Many2one(
        'exam.session', string="Session", required=True, ondelete='cascade', index=True,
    )
    supervisor_id = fields.Many2one(
        'exam.supervisor', string="Intervenant", required=True, ondelete='cascade',
    )
    notification_type = fields.Selection(
        [('initial', "Planning initial"), ('update', "Mise à jour")],
        string="Type", required=True, default='initial',
    )
    email = fields.Char(string="Adresse", readonly=True)
    send_date = fields.Datetime(string="Envoyée le", readonly=True)
    mail_id = fields.Many2one('mail.mail', string="E-mail", readonly=True, ondelete='set null')
    status = fields.Selection(
        [('waiting', "En attente"), ('sent', "Envoyé"), ('failed', "Échec")],
        string="Statut", compute='_compute_status', compute_sudo=True,
    )
    failure_reason = fields.Text(
        string="Cause de l'échec", compute='_compute_status', compute_sudo=True,
    )

    @api.depends('mail_id.state', 'mail_id.failure_reason')
    def _compute_status(self):
        for notification in self:
            state = notification.mail_id.state
            notification.status = {
                'sent': 'sent', 'received': 'sent', 'exception': 'failed', 'cancel': 'failed',
            }.get(state, 'waiting')
            notification.failure_reason = notification.mail_id.failure_reason

    @api.depends('session_id.name', 'supervisor_id.name')
    def _compute_display_name(self):
        for notification in self:
            notification.display_name = "%s – %s" % (
                notification.session_id.name or '', notification.supervisor_id.name or '',
            )

    def action_resend(self):
        for notification in self:
            if notification.session_id.state != 'published':
                raise UserError("Le planning n'est pas diffusé.")
        self._send()

    def _send(self):
        """Prépare tout d'abord, puis envoie.

        Un e-mail parti ne peut pas être annulé : si une préparation échoue,
        aucun e-mail n'est envoyé.
        """
        for notification in self:
            notification._prepare_mail()
        # Sans serveur d'envoi, l'e-mail passe en « Échec » sans bloquer Odoo.
        self.mail_id.sudo().send(raise_exception=False)

    def _prepare_mail(self):
        """Crée l'e-mail individuel et la notification interne Odoo."""
        self.ensure_one()
        session, supervisor = self.session_id, self.supervisor_id
        # Heures affichées dans le fuseau du responsable, planning limité à la session
        record = self.with_context(
            tz=session.user_id.tz or self.env.user.tz or 'UTC',
            exam_session_id=session.id,
        )
        update = self.notification_type == 'update'
        subject = "%s : %s" % (
            "Mise à jour de vos surveillances" if update else "Vos surveillances d'examens",
            session.name,
        )
        body = record.env['ir.qweb']._render('exam_management.mail_supervisor_planning', {
            'supervisor': record.supervisor_id,
            'session': record.session_id,
            'lines': record.supervisor_id._get_planning_lines(),
            'is_update': update,
            'link': '%s/odoo/action-exam_management.exam_my_assignment_action' % (
                session.get_base_url()) if supervisor.user_id else False,
        })
        mail = self.env['mail.mail'].sudo().create({
            'subject': subject,
            'body_html': body,
            'email_from': session.user_id.email_formatted or session.env.company.email_formatted,
            'email_to': supervisor.email,
            'attachment_ids': [(6, 0, record._create_pdf().ids)],
            'auto_delete': False,  # on garde l'e-mail pour suivre son statut
        })
        self.write({
            'mail_id': mail.id, 'email': supervisor.email, 'send_date': fields.Datetime.now(),
        })
        if supervisor.user_id:
            self.with_context(mail_activity_quick_update=True).activity_schedule(
                'mail.mail_activity_data_todo', summary=subject, user_id=supervisor.user_id.id,
            )

    def _create_pdf(self):
        """Pièce jointe PDF. Si le PDF échoue, l'e-mail part quand même."""
        self.ensure_one()
        try:
            content, _format = self.env['ir.actions.report']._render_qweb_pdf(
                'exam_management.action_report_supervisor_planning', self.supervisor_id.ids,
            )
        except UserError as error:
            _logger.warning("Planning PDF non généré : %s", error)
            return self.env['ir.attachment']
        return self.env['ir.attachment'].sudo().create({
            'name': 'planning_%s.pdf' % self.supervisor_id.matricule,
            'raw': content,
            'mimetype': 'application/pdf',
            'res_model': self._name,
            'res_id': self.id,
        })
