{
    'name': 'Gestion des examens',
    'version': '20.0.3.1.0',
    'summary': 'Planification des examens, des salles et des surveillants',
    'description': "Gestion des salles, des intervenants, des examens et des plannings.",
    'author': 'Mohito Raihana',
    'category': 'Services',
    'license': 'LGPL-3',
    'depends': ['mail'],  # « mail » apporte l'historique, les e-mails et les activités
    # L'ordre compte : la sécurité d'abord, puis les vues, puis les menus.
    'data': [
        'security/exam_groups.xml',
        'security/ir.access.csv',
        'data/exam_data.xml',
        'report/exam_reports.xml',
        'report/exam_report_templates.xml',
        'views/exam_room_views.xml',
        'views/exam_supervisor_views.xml',
        'views/exam_program_views.xml',
        'views/exam_assignment_views.xml',
        'views/exam_exam_views.xml',
        'views/exam_notification_views.xml',
        'views/exam_session_views.xml',
        'wizard/exam_availability_views.xml',
        'views/exam_menus.xml',
    ],
    'installable': True,
    'application': True,
}
