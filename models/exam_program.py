from odoo import fields, models


class ExamProgram(models.Model):
    _name = 'exam.program'
    _description = "Filière / formation"
    _order = 'code'

    name = fields.Char(string="Nom", required=True)
    code = fields.Char(string="Code", required=True)
    active = fields.Boolean(string="Actif", default=True)

    _code_unique = models.Constraint('unique(code)', "Ce code de filière existe déjà.")


class ExamGroup(models.Model):
    _name = 'exam.group'
    _description = "Groupe d'étudiants"
    _order = 'name'

    name = fields.Char(string="Groupe", required=True)
    program_id = fields.Many2one(
        'exam.program', string="Filière", required=True, ondelete='restrict',
    )
    level = fields.Char(string="Niveau", required=True, help="Exemple : GI1, GI2, GI3")
    size = fields.Integer(string="Nombre d'étudiants", required=True)
    active = fields.Boolean(string="Actif", default=True)

    _name_unique = models.Constraint(
        'unique(program_id, name)', "Ce groupe existe déjà dans cette filière.",
    )
    _size_positive = models.Constraint(
        'CHECK(size > 0)', "Le nombre d'étudiants doit être supérieur à zéro.",
    )


class ExamSubject(models.Model):
    _name = 'exam.subject'
    _description = "Matière"
    _order = 'code'

    name = fields.Char(string="Matière", required=True)
    code = fields.Char(string="Code", required=True)
    program_id = fields.Many2one(
        'exam.program', string="Filière", required=True, ondelete='restrict',
    )
    level = fields.Char(string="Niveau", required=True)
    semester = fields.Char(string="Semestre", required=True, help="Exemple : S1, S5")
    active = fields.Boolean(string="Actif", default=True)

    _code_unique = models.Constraint('unique(code)', "Ce code de matière existe déjà.")
