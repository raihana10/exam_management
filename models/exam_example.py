"""Jeu d'exemple : utile pour tester le module et faire une démonstration."""
from datetime import date

from odoo import api, models
from odoo.exceptions import UserError

ROOMS = [
    ('A101', "Salle A101", 'classroom', 40),
    ('A102', "Salle A102", 'classroom', 40),
    ('B201', "Salle B201", 'classroom', 30),
    ('LAB1', "Labo informatique 1", 'lab', 40),
    ('AMPHI1', "Amphithéâtre 1", 'amphitheater', 200),
]
SUPERVISORS = [
    ('ENS001', "Alami", "Karim", 'permanent'),
    ('ENS002', "Bennani", "Sara", 'temporary'),
    ('ADM001', "Idrissi", "Omar", 'administrative'),
    ('ENS003', "Tazi", "Leila", 'permanent'),
    ('ENS004', "Fassi", "Hassan", 'permanent'),
    ('ENS005', "Chraibi", "Nadia", 'permanent'),
    ('ENS006', "Berrada", "Youssef", 'temporary'),
    ('ADM002', "Mansouri", "Salma", 'administrative'),
]
GROUPS = [('GI1-A', 'GI1', 38), ('GI1-B', 'GI1', 35), ('GI2-A', 'GI2', 36), ('GI3-A', 'GI3', 28)]
# code, matière, niveau, semestre, groupes, responsable, type de salle exigé
SUBJECTS = [
    ('GI1-JAVA', "Programmation Java", 'GI1', 'S1', ['GI1-A', 'GI1-B'], 'ENS001', 'amphitheater'),
    ('GI1-BD', "Bases de données", 'GI1', 'S1', ['GI1-A', 'GI1-B'], 'ENS003', False),
    ('GI2-RES', "Réseaux", 'GI2', 'S3', ['GI2-A'], 'ENS004', False),
    ('GI2-WEB', "Développement web", 'GI2', 'S3', ['GI2-A'], 'ENS005', 'lab'),
    ('GI3-ERP', "ERP", 'GI3', 'S5', ['GI3-A'], 'ENS003', 'lab'),
    ('GI3-BI', "Informatique décisionnelle", 'GI3', 'S5', ['GI3-A'], 'ENS005', False),
]


class ExamSession(models.Model):
    _inherit = 'exam.session'

    @api.model
    def _get_or_create(self, model, key, value, vals):
        """Réutilise la fiche si elle existe déjà (même code), sinon la crée."""
        record = self.env[model].with_context(active_test=False).search(
            [(key, '=', value)], limit=1)
        return record or self.env[model].create({key: value, **vals})

    @api.model
    def action_load_example(self):
        name = "Session d'exemple – Janvier 2027"
        if self.search_count([('name', '=', name)]):
            raise UserError("La session d'exemple existe déjà.")
        for code, label, room_type, capacity in ROOMS:
            self._get_or_create('exam.room', 'code', code, {
                'name': label, 'room_type': room_type, 'capacity': capacity,
            })
        supervisors = {
            matricule: self._get_or_create('exam.supervisor', 'matricule', matricule, {
                'last_name': last, 'first_name': first, 'supervisor_type': kind,
                'email': '%s.%s@example.com' % (first.lower(), last.lower()),
                'department': "Administration" if kind == 'administrative' else "Informatique",
            })
            for matricule, last, first, kind in SUPERVISORS
        }
        program = self._get_or_create('exam.program', 'code', 'GI', {'name': "Génie Informatique"})
        groups = {
            group: self._get_or_create('exam.group', 'name', group, {
                'program_id': program.id, 'level': level, 'size': size,
            })
            for group, level, size in GROUPS
        }
        session = self.create({
            'name': name, 'semester': "Automne",
            'date_start': date(2027, 1, 12), 'date_end': date(2027, 1, 14),
        })
        session.action_generate_slots()
        for code, label, level, semester, group_names, responsible, room_type in SUBJECTS:
            subject = self._get_or_create('exam.subject', 'code', code, {
                'name': label, 'program_id': program.id, 'level': level, 'semester': semester,
            })
            self.env['exam.exam'].create({
                'session_id': session.id,
                'subject_id': subject.id,
                'group_ids': [(6, 0, [groups[group].id for group in group_names])],
                'responsible_id': supervisors[responsible].id,
                'room_type': room_type,
                'instructions': "Calculatrices et téléphones interdits.",
            })
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'exam.session',
            'res_id': session.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }
