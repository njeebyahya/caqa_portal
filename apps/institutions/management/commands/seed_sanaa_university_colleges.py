"""
Idempotent Seeder for Sana'a University's 6 Official Colleges, Departments, Academic Programs,
and 12 Dedicated Accounts (College Dean + College Quality Officer for each college)
with unified test password 'password123' so all appear automatically in the Login Quick-Test panel.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import User
from apps.institutions.models import AcademicProgram, College, Department, Institution
from apps.standards.models import AcademicSector


class Command(BaseCommand):
    help = "Seeds Sana'a University's 6 colleges, departments, programs, and Dean/Quality Officer accounts."

    def handle(self, *args, **options):
        inst = Institution.objects.filter(name__icontains='صنعاء').first()
        if not inst:
            inst = Institution.objects.create(
                name='جامعة صنعاء',
                name_en="Sana'a University",
                code='UNIV-SANAA',
                institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
                governorate='صنعاء',
                establishment_year=1970,
            )
            self.stdout.write(self.style.SUCCESS("Created base institution 'جامعة صنعاء' automatically."))

        Deg = AcademicProgram.DegreeLevel
        Sys = AcademicProgram.StudySystem
        Sec = AcademicSector

        COLLEGES_SPEC = [
            {
                'name': 'كلية الطب والعلوم الصحية',
                'establishment_year': 1983,
                'license_no': 'SU-LIC-MED-1983',
                'dean': {
                    'username': 'dean_med_sanaa',
                    'first_name': 'د. عماد مهيوب سلطان',
                    'last_name': '(عميد كلية الطب والعلوم الصحية)',
                    'email': 'dean.med@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'الطب البشري والعلوم الصحية',
                },
                'qo': {
                    'username': 'qo_med_sanaa',
                    'first_name': 'د. وفاء الخرساني',
                    'last_name': '(مسؤول جودة كلية الطب والعلوم الصحية)',
                    'email': 'qo.med@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'ضمان الجودة الطبية',
                },
                'departments': [
                    {
                        'name': 'قسم الطب البشري والجراحة',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الطب والجراحة', 'MED-MBBS', Deg.BACHELOR, Sec.MEDICAL_HEALTH, Sys.CREDIT_HOURS, 6.0, 210, 'بكالوريوس الطب والجراحة (MBBS)'),
                            ('ماجستير الطب البشري والعلوم السريرية', 'MED-MSC', Deg.MASTER, Sec.MEDICAL_HEALTH, Sys.CREDIT_HOURS, 2.0, 42, None),
                            ('دكتوراه الفلسفة في العلوم الطبية (PhD)', 'MED-PHD', Deg.PHD, Sec.MEDICAL_HEALTH, Sys.CREDIT_HOURS, 3.0, 54, None),
                            ('الدكتوراه الطبية التخصصية (MD)', 'MED-MD', Deg.PHD, Sec.MEDICAL_HEALTH, Sys.CREDIT_HOURS, 4.0, 72, None),
                        ],
                    },
                    {
                        'name': 'قسم المختبرات الطبية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس المختبرات الطبية', 'MED-MLS', Deg.BACHELOR, Sec.MEDICAL_HEALTH, Sys.CREDIT_HOURS, 4.0, 136, None),
                        ],
                    },
                ],
            },
            {
                'name': 'كلية الحاسوب وتكنولوجيا المعلومات',
                'establishment_year': 2006,
                'license_no': 'SU-LIC-FCIT-2006',
                'dean': {
                    'username': 'dean_cs_sanaa',
                    'first_name': 'عميد كلية الحاسوب وتكنولوجيا المعلومات',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'dean.fcit@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'علوم الحاسوب وتكنولوجيا المعلومات',
                },
                'qo': {
                    'username': 'qo_cs_sanaa',
                    'first_name': 'مسؤول جودة كلية الحاسوب وتكنولوجيا المعلومات',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'qo.fcit@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'ضمان جودة برامج الحاسوب',
                },
                'departments': [
                    {
                        'name': 'قسم علوم الحاسوب',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس علوم الحاسوب', 'CS-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                            ('بكالوريوس الذكاء الاصطناعي', 'AI-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                            ('ماجستير علوم الحاسوب', 'CS-MSC', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                            ('دكتوراه علوم الحاسوب', 'CS-PHD', Deg.PHD, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 3.0, 48, None),
                        ],
                    },
                    {
                        'name': 'قسم نظم المعلومات',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس نظم المعلومات', 'IS-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                            ('بكالوريوس علم البيانات', 'DS-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                            ('ماجستير العلوم في نظم المعلومات', 'IS-MSC', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم تكنولوجيا المعلومات',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس تكنولوجيا المعلومات', 'IT-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                            ('ماجستير تكنولوجيا المعلومات', 'IT-MSC', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم الأمن السيبراني',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الأمن السيبراني', 'CYB-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                            ('ماجستير الأمن السيبراني', 'CYB-MSC', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم الجرافيكس',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الجرافيكس والوسائط المتعددة', 'GFX-BSC', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 4.0, 132, None),
                        ],
                    },
                ],
            },
            {
                'name': 'كلية التجارة والاقتصاد',
                'establishment_year': 1973,
                'license_no': 'SU-LIC-COMM-1973',
                'dean': {
                    'username': 'dean_comm_sanaa',
                    'first_name': 'عميد كلية التجارة والاقتصاد',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'dean.comm@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'العلوم الاقتصادية والإدارية',
                },
                'qo': {
                    'username': 'qo_comm_sanaa',
                    'first_name': 'مسؤول جودة كلية التجارة والاقتصاد',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'qo.comm@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'ضمان جودة العلوم الإدارية والاقتصادية',
                },
                'departments': [
                    {
                        'name': 'قسم المحاسبة',
                        'head_name': 'د. محسن بابقي',
                        'programs': [
                            ('بكالوريوس المحاسبة والمراجعة', 'ACC-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                        ],
                    },
                    {
                        'name': 'قسم إدارة الأعمال',
                        'head_name': 'د. عبدالكريم محمد الدعيس',
                        'programs': [
                            ('بكالوريوس إدارة الأعمال', 'BUS-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس التسويق', 'MKT-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس إدارة الإنتاج', 'PRD-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                        ],
                    },
                    {
                        'name': 'قسم الاقتصاد والمالية',
                        'head_name': 'د. بشرى راوية',
                        'programs': [
                            ('بكالوريوس الاقتصاد', 'ECO-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس المالية', 'FIN-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس المصرفية', 'BNK-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس تمويل المشروعات الصغيرة', 'SME-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                        ],
                    },
                    {
                        'name': 'قسم العلوم السياسية',
                        'head_name': 'د. نهى السدمي',
                        'programs': [
                            ('بكالوريوس النظرية والفكر السياسي', 'POL-TH', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس العلاقات الدولية', 'POL-IR', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس النظم السياسية والإدارة العامة', 'POL-PA', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                        ],
                    },
                    {
                        'name': 'قسم الإحصاء والمعلومات',
                        'head_name': 'د. فؤاد المخلافي',
                        'programs': [
                            ('بكالوريوس الإحصاء والمعلومات', 'STA-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                            ('بكالوريوس التأمين', 'INS-BSC', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 130, None),
                        ],
                    },
                ],
            },
            {
                'name': 'كلية الهندسة',
                'establishment_year': 1983,
                'license_no': 'SU-LIC-ENG-1983',
                'dean': {
                    'username': 'dean_eng_sanaa',
                    'first_name': 'د. عادل صالح أحمد راوع',
                    'last_name': '(عميد كلية الهندسة)',
                    'email': 'dean.eng@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'الهندسة',
                },
                'qo': {
                    'username': 'qo_eng_sanaa',
                    'first_name': 'د. عصام الضبيبي',
                    'last_name': '(مسؤول جودة كلية الهندسة)',
                    'email': 'qo.eng@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'ضمان جودة البرامج الهندسية',
                },
                'departments': [
                    {
                        'name': 'قسم الهندسة المدنية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الهندسة المدنية', 'ENG-CIV-B', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 5.0, 165, None),
                            ('ماجستير الهندسة المدنية', 'ENG-CIV-M', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم الهندسة المعمارية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الهندسة المعمارية', 'ENG-ARC-B', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 5.0, 165, None),
                            ('ماجستير الهندسة المعمارية', 'ENG-ARC-M', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم الهندسة الكهربائية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الهندسة الكهربائية', 'ENG-ELE-B', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 5.0, 165, None),
                            ('ماجستير الهندسة الكهربائية', 'ENG-ELE-M', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                            ('بكالوريوس هندسة الحاسوب والتحكم', 'ENG-CCE-B', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 5.0, 165, 'بكالوريوس هندسة الحاسوب والتحكم'),
                        ],
                    },
                    {
                        'name': 'قسم الهندسة الميكانيكية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الهندسة الميكانيكية', 'ENG-MEC-B', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 5.0, 165, None),
                            ('ماجستير الهندسة الميكانيكية', 'ENG-MEC-M', Deg.MASTER, Sec.ENGINEERING_TECH, Sys.CREDIT_HOURS, 2.0, 36, None),
                        ],
                    },
                ],
            },
            {
                'name': 'كلية العلوم',
                'establishment_year': 1974,
                'license_no': 'SU-LIC-SCI-1974',
                'dean': {
                    'username': 'dean_sci_sanaa',
                    'first_name': 'د. محمد صالح قصيلة',
                    'last_name': '(عميد كلية العلوم)',
                    'email': 'dean.sci@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'العلوم الأساسية',
                },
                'qo': {
                    'username': 'qo_sci_sanaa',
                    'first_name': 'مسؤول جودة كلية العلوم',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'qo.sci@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'ضمان جودة العلوم الأساسية',
                },
                'departments': [
                    {
                        'name': 'قسم الرياضيات',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الرياضيات', 'SCI-MTH-B', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                            ('ماجستير الرياضيات', 'SCI-MTH-M', Deg.MASTER, Sec.BASIC_SCIENCES, Sys.SEMESTER, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم الفيزياء',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الفيزياء', 'SCI-PHY-B', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                            ('ماجستير الفيزياء', 'SCI-PHY-M', Deg.MASTER, Sec.BASIC_SCIENCES, Sys.SEMESTER, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم الكيمياء',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الكيمياء', 'SCI-CHM-B', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                            ('ماجستير الكيمياء', 'SCI-CHM-M', Deg.MASTER, Sec.BASIC_SCIENCES, Sys.SEMESTER, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم علوم الحياة (الأحياء)',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس علوم الحياة (الأحياء)', 'SCI-BIO-B', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                            ('ماجستير علوم الحياة (الأحياء)', 'SCI-BIO-M', Deg.MASTER, Sec.BASIC_SCIENCES, Sys.SEMESTER, 2.0, 36, None),
                        ],
                    },
                    {
                        'name': 'قسم علوم الأرض والبيئة',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس علوم الأرض والبيئة', 'SCI-GEO-B', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                            ('ماجستير علوم الأرض والبيئة', 'SCI-GEO-M', Deg.MASTER, Sec.BASIC_SCIENCES, Sys.SEMESTER, 2.0, 36, None),
                        ],
                    },
                ],
            },
            {
                'name': 'كلية التربية – خولان',
                'establishment_year': 1998,
                'license_no': 'SU-LIC-EDU-KHW-1998',
                'dean': {
                    'username': 'dean_edu_khawlan_sanaa',
                    'first_name': 'عميد كلية التربية – خولان',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'dean.edukhawlan@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'التربية والعلوم الإنسانية والتطبيقية',
                },
                'qo': {
                    'username': 'qo_edu_khawlan_sanaa',
                    'first_name': 'مسؤول جودة كلية التربية – خولان',
                    'last_name': '(جامعة صنعاء)',
                    'email': 'qo.edukhawlan@su.edu.ye',
                    'academic_title': 'دكتور',
                    'specialization': 'ضمان جودة البرامج التربوية',
                },
                'departments': [
                    {
                        'name': 'قسم اللغة العربية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس اللغة العربية (تربوي)', 'EDK-ARB', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                    {
                        'name': 'قسم اللغة الإنجليزية',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس اللغة الإنجليزية (تربوي)', 'EDK-ENG', Deg.BACHELOR, Sec.HUMANITIES_ADMIN, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                    {
                        'name': 'قسم الرياضيات',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الرياضيات (تربوي)', 'EDK-MTH', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                    {
                        'name': 'قسم الفيزياء',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الفيزياء (تربوي)', 'EDK-PHY', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                    {
                        'name': 'قسم الكيمياء',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الكيمياء (تربوي)', 'EDK-CHM', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                    {
                        'name': 'قسم علوم الحياة (الأحياء)',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس الأحياء (تربوي)', 'EDK-BIO', Deg.BACHELOR, Sec.BASIC_SCIENCES, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                    {
                        'name': 'قسم معلم الحاسوب',
                        'head_name': '',
                        'programs': [
                            ('بكالوريوس معلم الحاسوب', 'EDK-CST', Deg.BACHELOR, Sec.ENGINEERING_TECH, Sys.SEMESTER, 4.0, 132, None),
                        ],
                    },
                ],
            },
        ]

        def upsert_user(spec, role, college):
            u, _ = User.objects.get_or_create(
                username=spec['username'],
                defaults={'email': spec['email']},
            )
            u.first_name = spec['first_name']
            u.last_name = spec['last_name']
            u.email = spec['email']
            u.role = role
            u.institution = inst
            u.college = college
            u.academic_title = spec.get('academic_title', 'دكتور')
            u.specialization = spec.get('specialization', '')
            u.approval_status = User.ApprovalStatus.APPROVED
            u.is_active = True
            u.is_locked = False
            u.failed_login_attempts = 0
            u.set_password('password123')
            u.save()
            return u

        total_depts = 0
        total_progs = 0

        with transaction.atomic():
            for cspec in COLLEGES_SPEC:
                col, _ = College.objects.get_or_create(
                    institution=inst,
                    name=cspec['name'],
                    defaults={
                        'establishment_year': cspec['establishment_year'],
                        'ministry_license_number': cspec['license_no'],
                    },
                )
                if not col.establishment_year:
                    col.establishment_year = cspec['establishment_year']
                if not col.ministry_license_number:
                    col.ministry_license_number = cspec['license_no']

                dean_user = upsert_user(cspec['dean'], User.Roles.COLLEGE_DEAN, col)
                qo_user = upsert_user(cspec['qo'], User.Roles.COLLEGE_QUALITY_OFFICER, col)

                col.dean_user = dean_user
                col.dean_name = f"{cspec['dean']['first_name']}".strip()
                col.quality_officer_user = qo_user
                col.save()

                c_depts = 0
                c_progs = 0
                for dspec in cspec['departments']:
                    dept, _ = Department.objects.update_or_create(
                        college=col,
                        name=dspec['name'],
                        defaults={
                            'head_name': dspec.get('head_name', ''),
                            'establishment_year': cspec['establishment_year'],
                            'ministry_license_number': cspec['license_no'],
                        },
                    )
                    c_depts += 1
                    total_depts += 1

                    for pname, pcode, deg, sec, sys_mode, dur, hrs, existing_alias in dspec['programs']:
                        prog = None
                        if existing_alias:
                            prog = AcademicProgram.objects.filter(college=col, name=existing_alias).first()
                        if not prog:
                            prog = AcademicProgram.objects.filter(college=col, name=pname).first()

                        if prog:
                            prog.department = dept
                            prog.code = prog.code or pcode
                            prog.degree_level = deg
                            prog.academic_sector = sec
                            prog.study_system = sys_mode
                            prog.study_duration_years = dur
                            prog.total_credit_hours = hrs
                            if dspec.get('head_name'):
                                prog.department_head = dspec['head_name']
                            if not prog.ministry_approval_decree:
                                prog.ministry_approval_decree = cspec['license_no']
                            prog.save()
                        else:
                            AcademicProgram.objects.create(
                                college=col,
                                department=dept,
                                name=pname,
                                code=pcode,
                                degree_level=deg,
                                academic_sector=sec,
                                study_system=sys_mode,
                                study_duration_years=dur,
                                total_credit_hours=hrs,
                                department_head=dspec.get('head_name', ''),
                                ministry_approval_decree=cspec['license_no'],
                                admissions_status=AcademicProgram.AdmissionsStatus.OPEN,
                            )
                        c_progs += 1
                        total_progs += 1

                self.stdout.write(
                    f"[OK] {col.name}: dean={dean_user.username} ({col.dean_name}), "
                    f"qo={qo_user.username}, depts={c_depts}, progs={c_progs}"
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Done! Seeded 6 colleges, {total_depts} departments, {total_progs} programs, and 12 Dean/QO accounts for {inst.name}."
            )
        )
