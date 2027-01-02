"""
Helpers for Stage 1 Accreditation Application Intake & Official Report:
  1. Academic Program Profile (بروفايل البرنامج الأكاديمي — 15 profile fields + 8-col review panel + 15 milestone dates).
  2. Institutional Preliminary Tables (الجداول التمهيدية للدراسة الذاتية المؤسسية — دليل مارس 2022م ص10–15)
     saved directly to SelfStudyReport.preliminary_data for seamless reuse in Stage (ب).
  3. Multi-condition Eligibility Attachments (ApplicationEligibilityAttachment).
"""
from .models import ApplicationEligibilityAttachment


def extract_program_profile_from_post(request, institution, college=None, program=None) -> dict:
    """Extracts the 15 official Academic Program Profile fields from POST with smart fallbacks."""
    p = request.POST
    default_prog_name = program.name if program else ''
    default_dept_name = (
        program.department.name
        if (program and getattr(program, 'department_id', None))
        else ''
    )
    default_col_name = (
        program.college.name
        if (program and program.college_id)
        else (college.name if college else '')
    )
    default_uni_name = institution.name if institution else ''
    default_license_ref = (
        (getattr(program, 'ministry_approval_decree', '') or '')
        if program
        else (getattr(institution, 'decree_number', '') or '')
    )
    default_duration = f"{program.study_duration_years} سنوات" if (program and program.study_duration_years) else ''
    default_system = program.get_study_system_display() if program else ''
    default_credits = str(program.total_credit_hours) if (program and program.total_credit_hours) else ''
    default_degree = program.get_degree_level_display() if program else ''
    default_capacity = str(program.approved_seat_capacity) if (program and program.approved_seat_capacity) else ''
    addr_parts = [x for x in [getattr(institution, 'governorate', ''), getattr(institution, 'city', ''), getattr(institution, 'address', '')] if (x or '').strip()]
    default_address = ' — '.join(dict.fromkeys(addr_parts))

    return {
        'program_name': p.get('profile_program_name', '').strip() or default_prog_name,
        'department_name': p.get('profile_department_name', '').strip() or default_dept_name,
        'college_name': p.get('profile_college_name', '').strip() or default_col_name,
        'university_name': p.get('profile_university_name', '').strip() or default_uni_name,
        'initial_license_ref_date': p.get('profile_initial_license_ref_date', '').strip() or default_license_ref,
        'program_start_date': p.get('profile_program_start_date', '').strip(),
        'study_duration': p.get('profile_study_duration', '').strip() or default_duration,
        'study_system': p.get('profile_study_system', '').strip() or default_system,
        'total_credit_hours': p.get('profile_total_credit_hours', '').strip() or default_credits,
        'study_language': p.get('profile_study_language', '').strip() or 'العربية / الإنجليزية',
        'certificate_title': p.get('profile_certificate_title', '').strip() or (f"{default_degree} في {default_prog_name}".strip() if default_prog_name else default_degree),
        'graduated_cohorts_count': p.get('profile_graduated_cohorts_count', '').strip(),
        'seat_capacity': p.get('profile_seat_capacity', '').strip() or default_capacity,
        'self_eval_date': p.get('profile_self_eval_date', '').strip(),
        'address': p.get('profile_address', '').strip() or default_address,
    }


def extract_institutional_preliminary_from_post(request, institution) -> dict:
    """
    Extracts Official Institutional Self-Study Preliminary Tables (دليل مارس 2022م — ص10–15)
    using the exact same schema used in Stage (ب) (`SelfStudyReport.preliminary_data`) so data
    syncs seamlessly without re-entry.
    """
    p = request.POST
    has_inst_fields = any(
        k in p for k in ('owner_name', 'founding_decree_ref', 'strategic_vision', 'president_full_name')
    )
    if not has_inst_fields:
        return {}

    data = {
        'institution_info': {
            'owner_name': p.get('owner_name', '').strip(),
            'owner_nationality': p.get('owner_nationality', '').strip() or 'يمنية',
            'initial_license_ref': p.get('initial_license_ref', '').strip(),
            'founding_decree_ref': p.get('founding_decree_ref', '').strip() or (institution.decree_number or ''),
            'establishment_year': p.get('establishment_year', '').strip() or (str(institution.establishment_year) if institution.establishment_year else ''),
            'board_of_trustees': p.get('board_of_trustees', '').strip(),
            'colleges_count': p.get('colleges_count', '').strip() or str(institution.colleges.count()),
            'departments_count': p.get('departments_count', '').strip(),
            'described_programs_count': p.get('described_programs_count', '').strip(),
            'undescribed_programs_count': p.get('undescribed_programs_count', '').strip(),
            'affiliated_centers': p.get('affiliated_centers', '').strip(),
            'branches': p.get('branches', '').strip(),
            'address': p.get('address', '').strip() or (institution.address or institution.governorate or ''),
            'website': p.get('website', '').strip() or (institution.website or ''),
            'email': p.get('email', '').strip() or (institution.official_email or ''),
            'phone': p.get('phone', '').strip() or (institution.official_phone or ''),
        },
        'president_info': {
            'full_name': p.get('president_full_name', '').strip() or (institution.president_name or ''),
            'academic_rank': p.get('president_rank', '').strip(),
            'qualification': p.get('president_qualification', '').strip(),
            'specialization': p.get('president_specialization', '').strip(),
            'appointment_date': p.get('president_appointment_date', '').strip(),
            'mobile': p.get('president_mobile', '').strip(),
            'email': p.get('president_email', '').strip(),
        },
        'strategic_directions': {
            'vision': p.get('strategic_vision', '').strip(),
            'mission': p.get('strategic_mission', '').strip(),
            'values': p.get('strategic_values', '').strip(),
            'goals': p.get('strategic_goals', '').strip(),
        },
    }

    t_names = p.getlist('team_full_name')
    t_quals = p.getlist('team_qualification')
    t_specs = p.getlist('team_specialization')
    t_roles = p.getlist('team_role')
    t_stds = p.getlist('team_assigned_standards')
    t_phones = p.getlist('team_phone')
    t_emails = p.getlist('team_email')
    team_rows = []
    for i, nm in enumerate(t_names):
        nm_clean = (nm or '').strip()
        if not nm_clean:
            continue
        team_rows.append({
            'full_name': nm_clean,
            'qualification': (t_quals[i] if i < len(t_quals) else '').strip(),
            'specialization': (t_specs[i] if i < len(t_specs) else '').strip(),
            'role': (t_roles[i] if i < len(t_roles) else 'عضو').strip() or 'عضو',
            'assigned_standards': (t_stds[i] if i < len(t_stds) else '').strip(),
            'phone': (t_phones[i] if i < len(t_phones) else '').strip(),
            'email': (t_emails[i] if i < len(t_emails) else '').strip(),
        })
    if team_rows:
        data['ssr_team_members'] = team_rows

    return data


def save_eligibility_attachments_from_request(request, application, user=None) -> int:
    """
    Saves all condition-specific eligibility attachments uploaded from the user's device:
      - Named fixed condition inputs:
          * att_establishment_decree
          * att_final_license
          * att_first_cohort_proof
          * att_internal_qa_manual
          * att_program_opening_decree
          * att_academic_structure
      - Dynamic extra attachments list:
          * extra_att_type[], extra_att_title[], extra_att_ref[], extra_att_file[]
    """
    saved = 0
    uploader = user or getattr(request, 'user', None)
    if uploader and not getattr(uploader, 'is_authenticated', False):
        uploader = None

    named_specs = [
        (
            'att_establishment_decree',
            'att_establishment_decree_ref',
            ApplicationEligibilityAttachment.RequirementType.ESTABLISHMENT_DECREE,
            'وثيقة قرار الإنشاء / التأسيس',
        ),
        (
            'att_final_license',
            'att_final_license_ref',
            ApplicationEligibilityAttachment.RequirementType.FINAL_LICENSE,
            'وثيقة الترخيص الوزاري النهائي الساري',
        ),
        (
            'att_first_cohort_proof',
            'att_first_cohort_proof_ref',
            ApplicationEligibilityAttachment.RequirementType.FIRST_COHORT_PROOF,
            'وثيقة إثبات تخريج الدفعة الأولى على الأقل',
        ),
        (
            'att_internal_qa_manual',
            'att_internal_qa_manual_ref',
            ApplicationEligibilityAttachment.RequirementType.INTERNAL_QA_MANUAL,
            'دليل نظام الجودة الداخلي للمؤسسة',
        ),
        (
            'att_program_opening_decree',
            'att_program_opening_decree_ref',
            ApplicationEligibilityAttachment.RequirementType.PROGRAM_OPENING_DECREE,
            'قرار فتح واستحداث البرنامج الأكاديمي',
        ),
        (
            'att_academic_structure',
            'att_academic_structure_ref',
            ApplicationEligibilityAttachment.RequirementType.ACADEMIC_STRUCTURE,
            'الهيكل التنظيمي وبيانات الكليات والأقسام والهيئة التدريسية',
        ),
    ]

    for file_key, ref_key, req_type, default_title in named_specs:
        f = request.FILES.get(file_key)
        if f:
            ref_val = request.POST.get(ref_key, '').strip()
            ApplicationEligibilityAttachment.objects.create(
                application=application,
                requirement_type=req_type,
                title=default_title,
                reference_number=ref_val,
                file=f,
                uploaded_by=uploader,
            )
            saved += 1

    # Dynamic additional attachments
    extra_files = request.FILES.getlist('extra_att_file')
    extra_types = request.POST.getlist('extra_att_type')
    extra_titles = request.POST.getlist('extra_att_title')
    extra_refs = request.POST.getlist('extra_att_ref')
    valid_types = {c[0] for c in ApplicationEligibilityAttachment.RequirementType.choices}

    for idx, f in enumerate(extra_files):
        if not f:
            continue
        r_type = (extra_types[idx] if idx < len(extra_types) else '').strip()
        if r_type not in valid_types:
            r_type = ApplicationEligibilityAttachment.RequirementType.OTHER
        r_title = (extra_titles[idx] if idx < len(extra_titles) else '').strip() or f.name
        r_ref = (extra_refs[idx] if idx < len(extra_refs) else '').strip()
        ApplicationEligibilityAttachment.objects.create(
            application=application,
            requirement_type=r_type,
            title=r_title[:255],
            reference_number=r_ref[:120],
            file=f,
            uploaded_by=uploader,
        )
        saved += 1

    return saved


def _fmt_dt(val):
    if not val:
        return '—'
    try:
        return val.strftime('%Y-%m-%d')
    except Exception:
        return str(val)


def build_program_profile_report_context(application) -> dict:
    """
    Builds the complete official Program Profile structure matching the CAQA Word template:
      - External Review Panel table (8 columns)
      - 15 Academic Program fields
      - 15 Cumulative Lifecycle Milestone Dates (auto-populated from live cycle records)
    """
    prof = dict(application.program_profile_data or {})
    inst = application.institution
    prog = application.program
    col = application.effective_college

    addr_parts = [x for x in [inst.governorate, inst.city, inst.address] if (x or '').strip()]
    fallback_addr = ' — '.join(dict.fromkeys(addr_parts)) or '—'

    program_rows = [
        ('اسم البرنامج الأكاديمي', prof.get('program_name') or (prog.name if prog else '—')),
        ('اسم القسم / الأقسام العلمية المشرفة على البرنامج', prof.get('department_name') or (prog.department.name if (prog and prog.department_id) else '—')),
        ('اسم الكلية المشرفة على البرنامج', prof.get('college_name') or (col.name if col else '—')),
        ('اسم الجامعة', prof.get('university_name') or inst.name),
        ('رقم وتاريخ الترخيص الأولي / النهائي', prof.get('initial_license_ref_date') or (application.linked_license.license_number if application.linked_license_id else (prog.ministry_approval_decree if prog and prog.ministry_approval_decree else (inst.decree_number or '—')))),
        ('تاريخ بدء تنفيذ البرنامج', prof.get('program_start_date') or '—'),
        ('مدة الدراسة بالبرنامج', prof.get('study_duration') or (f"{prog.study_duration_years} سنوات" if (prog and prog.study_duration_years) else '—')),
        ('نظام الدراسة بالبرنامج', prof.get('study_system') or (prog.get_study_system_display() if prog else '—')),
        ('إجمالي الساعات المعتمدة لمنح المؤهل (الدرجة العلمية)', prof.get('total_credit_hours') or (str(prog.total_credit_hours) if (prog and prog.total_credit_hours) else '—')),
        ('لغة الدراسة في البرنامج', prof.get('study_language') or 'العربية / الإنجليزية'),
        ('مسمى الشهادة التي يمنحها البرنامج', prof.get('certificate_title') or (f"{prog.get_degree_level_display()} {prog.name}" if prog else '—')),
        ('عدد الدفع المتخرجة من البرنامج', prof.get('graduated_cohorts_count') or (f"تخرج الدفعة الأولى: {application.first_cohort_graduation_year}" if application.first_cohort_graduation_year else '—')),
        ('الطاقة الاستيعابية', prof.get('seat_capacity') or (str(prog.approved_seat_capacity) if (prog and prog.approved_seat_capacity) else '—')),
        ('تاريخ التقييم الذاتي للبرنامج', prof.get('self_eval_date') or _fmt_dt(getattr(getattr(application, 'self_study_report', None), 'ssr_submitted_at', None))),
        ('العنوان', prof.get('address') or fallback_addr),
    ]

    # Auto-populate review panel members (8 columns) when formed
    panel_rows = []
    review_team = getattr(application, 'review_team', None)
    if review_team:
        if review_team.chairperson:
            u = review_team.chairperson
            panel_rows.append({
                'name': u.get_full_name() or u.username,
                'qualification': getattr(u, 'academic_title', '') or 'دكتوراه',
                'specialization': getattr(u, 'specialization', '') or '—',
                'role': 'رئيس الفريق',
                'email': u.email or '—',
                'phone': getattr(u, 'phone', '') or '—',
            })
        for m in review_team.members.select_related('user').all():
            u = m.user
            if review_team.chairperson_id and u.id == review_team.chairperson_id:
                continue
            panel_rows.append({
                'name': u.get_full_name() or u.username,
                'qualification': getattr(u, 'academic_title', '') or 'دكتوراه',
                'specialization': getattr(u, 'specialization', '') or '—',
                'role': 'عضو مراجع خارجي',
                'email': u.email or '—',
                'phone': getattr(u, 'phone', '') or '—',
            })

    # Auto-populate cumulative lifecycle dates (matches bottom half of CAQA Word profile)
    agr = getattr(application, 'agreement', None)
    ssr = getattr(application, 'self_study_report', None)
    readiness = application.initial_readiness_checks.order_by('-checked_at').first()
    prop = application.panel_proposals.order_by('-proposed_at').first()
    desk_rep = getattr(application, 'reviewer_desk_report', None)
    visit = getattr(application, 'site_visit', None)
    final_rep = getattr(application, 'final_evaluation_report', None)
    ext_rep = getattr(application, 'external_report', None)
    tr_comm = getattr(application, 'technical_report_review', None)
    dec = getattr(application, 'council_decision', None)
    cert = getattr(dec, 'certificate', None) if dec else None

    review_team_dt = (
        getattr(review_team, 'assigned_at', None)
        or getattr(review_team, 'created_at', None)
        or getattr(review_team, 'formed_at', None)
    ) if review_team else None

    milestone_rows = [
        ('تاريخ توقيع الاتفاقية مع المجلس', _fmt_dt(getattr(agr, 'chairman_signed_at', None) if agr else None)),
        ('تاريخ التحقق من الجاهزية', _fmt_dt(getattr(readiness, 'checked_at', None) if readiness else None)),
        ('تاريخ استلام وثائق البرنامج (التقييم الذاتي)', _fmt_dt(getattr(ssr, 'ssr_submitted_at', None) or getattr(ssr, 'submitted_at', None) if ssr else None)),
        ('رقم وتاريخ قرار تشكيل فريق المراجعة الخارجية', f"{getattr(prop, 'proposal_number', '')} ({_fmt_dt(getattr(prop, 'approved_at', None) or getattr(prop, 'proposed_at', None))})" if prop else '—'),
        ('تاريخ أول اجتماع للفريق', _fmt_dt(review_team_dt)),
        ('تسليم التقرير الأولي', _fmt_dt(getattr(desk_rep, 'submitted_at', None) if desk_rep else None)),
        ('تاريخ الزيارة الميدانية', f"{_fmt_dt(getattr(visit, 'start_date', None))} ← {_fmt_dt(getattr(visit, 'end_date', None))}" if visit else '—'),
        ('تاريخ تسليم التقرير النهائي', _fmt_dt(getattr(final_rep, 'submitted_at', None) if final_rep else (getattr(ext_rep, 'submitted_at', None) if ext_rep else None))),
        ('تاريخ إرسال التوصيات للجامعة', _fmt_dt(getattr(final_rep, 'recommendations_sent_to_uni_at', None) if final_rep else None)),
        ('تاريخ استلام الرد على التوصيات', _fmt_dt(getattr(final_rep, 'uni_recommendations_replied_at', None) if final_rep else (getattr(ext_rep, 'institution_reply_date', None) if ext_rep else None))),
        ('تاريخ مناقشة الفريق لردود الجامعة (المحضر المشترك)', _fmt_dt(getattr(tr_comm, 'joint_minutes_signed_at', None) if tr_comm else None)),
        ('تاريخ اجتماع المجلس لمناقشة التقرير', _fmt_dt(getattr(dec.meeting, 'meeting_date', None) if (dec and getattr(dec, 'meeting_id', None)) else None)),
        ('تاريخ قرار الاعتماد', _fmt_dt(getattr(dec, 'decision_date', None) or getattr(dec, 'created_at', None) if dec else None)),
        ('تاريخ الإشهار في السجل الوطني', _fmt_dt(getattr(cert, 'published_in_registry_at', None) or getattr(cert, 'issue_date', None) if cert else None)),
    ]

    return {
        'program_rows': program_rows,
        'panel_rows': panel_rows,
        'milestone_rows': milestone_rows,
        'has_profile_data': bool(prof),
    }
