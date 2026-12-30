"""
Authoritative Engine for the Yemeni CAQA «دليل استحداث برنامج أكاديمي — نسخة مايو 2023م»:
  - Phase 2: 4 Official Introductory Tables (Institution, President, Program, Dept Chair)
             + Statistical Annexes (Std 3 Councils, Std 4 Faculty & Load, Std 6 Facilities)
             + Live Faculty Hard-Veto & Physical Facilities Compliance Diagnostics.
  - Phase 3: Weighted Scoring Engine, Std 6 Redistribution Rules, >=80% Gate, & Seat Capacity Calculator.
"""
from decimal import Decimal

from apps.institutions.models import OpeningRequest


def _to_int(val, default=0):
    try:
        if val in (None, ''):
            return default
        return max(0, int(float(str(val).strip())))
    except (ValueError, TypeError):
        return default


def _to_float(val, default=0.0):
    try:
        if val in (None, ''):
            return default
        return max(0.0, float(str(val).strip()))
    except (ValueError, TypeError):
        return default


def build_intro_tables_context(opening_req):
    """
    Merges saved `opening_req.intro_tables_data` with smart auto-prefills from
    Institution, target_college, and OpeningRequest for all 4 Official Introductory Tables.
    """
    raw = opening_req.intro_tables_data or {}
    inst = opening_req.institution
    col = opening_req.target_college

    t1_raw = raw.get('institution') or {}
    t1 = {
        'institution_name': t1_raw.get('institution_name') or (inst.name if inst else ''),
        'institution_type': t1_raw.get('institution_type') or (inst.get_institution_type_display() if inst else ''),
        'hq_location': t1_raw.get('hq_location') or (f"{inst.governorate} - {inst.city}".strip(' -') if inst else ''),
        'owner_name': t1_raw.get('owner_name', ''),
        'owner_nationality': t1_raw.get('owner_nationality', 'يمني'),
        'initial_license_ref': t1_raw.get('initial_license_ref') or (opening_req.initial_license_number or ''),
        'owning_entity': t1_raw.get('owning_entity', ''),
        'decree_ref': t1_raw.get('decree_ref') or (inst.decree_number if inst else ''),
        'phone': t1_raw.get('phone') or (inst.official_phone if inst else ''),
        'website': t1_raw.get('website') or (inst.website if inst else ''),
        'email': t1_raw.get('email') or (inst.official_email if inst else ''),
        'address': t1_raw.get('address') or (inst.address if inst else ''),
        'board_of_trustees': t1_raw.get('board_of_trustees', ''),
        'college_name_and_date': t1_raw.get('college_name_and_date') or (
            f"{col.name} ({col.establishment_year or '—'})" if col else ''
        ),
    }

    t2_raw = raw.get('president') or {}
    t2 = {
        'full_name': t2_raw.get('full_name') or (inst.president_name if inst else ''),
        'qualification': t2_raw.get('qualification', ''),
        'academic_rank': t2_raw.get('academic_rank', ''),
        'nationality': t2_raw.get('nationality', 'يمني'),
        'appointment_date': t2_raw.get('appointment_date', ''),
        'issuing_authority': t2_raw.get('issuing_authority', ''),
        'decree_ref': t2_raw.get('decree_ref', ''),
        'personal_phone': t2_raw.get('personal_phone', ''),
        'office_phone_fax': t2_raw.get('office_phone_fax', ''),
        'email': t2_raw.get('email', ''),
        'committee_notes': t2_raw.get('committee_notes', ''),
    }

    t3_raw = raw.get('program') or {}
    t3 = {
        'program_name_and_degree': t3_raw.get('program_name_and_degree') or (
            f"{opening_req.proposed_name} — {opening_req.get_degree_level_display() or opening_req.get_entity_type_display()}"
        ),
        'college_name': t3_raw.get('college_name') or (col.name if col else ''),
        'total_credit_hours': t3_raw.get('total_credit_hours', ''),
        'study_years': t3_raw.get('study_years', ''),
        'degree_granting_authority': t3_raw.get('degree_granting_authority') or (inst.name if inst else ''),
        'program_owning_authority': t3_raw.get('program_owning_authority') or (col.name if col else ''),
        'study_language': t3_raw.get('study_language', 'العربية / الإنجليزية'),
        'expected_start_year': t3_raw.get('expected_start_year') or (opening_req.academic_year or ''),
        'delivery_mode': t3_raw.get('delivery_mode', 'انتظام حضوري'),
        'execution_location': t3_raw.get('execution_location') or (inst.governorate if inst else ''),
        'study_system': t3_raw.get('study_system', 'نظام الساعات المعتمدة'),
        'total_duration': t3_raw.get('total_duration', ''),
        'target_professions': t3_raw.get('target_professions', ''),
        'target_qualification_levels': t3_raw.get('target_qualification_levels', ''),
        'admission_prerequisite': t3_raw.get('admission_prerequisite', 'الثانوية العامة (القسم العلمي/الأدبي حسب التخصص)'),
        'admission_grade': t3_raw.get('admission_grade', ''),
        'context_and_market_survey': t3_raw.get('context_and_market_survey', ''),
        'university_councils_approvals': t3_raw.get('university_councils_approvals', ''),
        'college_council_members': t3_raw.get('college_council_members', ''),
        'servicing_departments': t3_raw.get('servicing_departments', ''),
        'committee_notes': t3_raw.get('committee_notes', ''),
    }

    t4_raw = raw.get('dept_chair') or {}
    t4 = {
        'full_name': t4_raw.get('full_name', ''),
        'qualification': t4_raw.get('qualification', ''),
        'academic_rank': t4_raw.get('academic_rank', ''),
        'exact_specialization': t4_raw.get('exact_specialization', ''),
        'nationality': t4_raw.get('nationality', 'يمني'),
        'appointment_date': t4_raw.get('appointment_date', ''),
        'issuing_authority': t4_raw.get('issuing_authority', ''),
        'decree_ref': t4_raw.get('decree_ref', ''),
        'personal_phone': t4_raw.get('personal_phone', ''),
        'office_phone_fax': t4_raw.get('office_phone_fax', ''),
        'email': t4_raw.get('email', ''),
        'committee_notes': t4_raw.get('committee_notes', ''),
    }

    # Compute key completion metrics across the 4 introductory tables
    key_fields = [
        t1['institution_name'], t1['owner_name'], t1['decree_ref'], t1['board_of_trustees'],
        t2['full_name'], t2['qualification'], t2['academic_rank'], t2['decree_ref'],
        t3['total_credit_hours'], t3['study_years'], t3['target_professions'],
        t3['admission_grade'], t3['context_and_market_survey'], t3['university_councils_approvals'],
        t3['college_council_members'], t3['servicing_departments'],
        t4['full_name'], t4['qualification'], t4['academic_rank'], t4['exact_specialization'],
    ]
    filled = sum(1 for v in key_fields if str(v or '').strip())
    total = len(key_fields)
    pct = int(round((filled / total) * 100)) if total else 0

    return {
        't1': t1,
        't2': t2,
        't3': t3,
        't4': t4,
        'filled_count': filled,
        'total_count': total,
        'completion_percent': pct,
        'has_president_qual_file': bool(opening_req.president_qualification_file),
        'has_dept_chair_qual_file': bool(opening_req.dept_chair_qualification_file),
    }


def build_statistical_annexes_context(opening_req):
    """
    Returns normalized structures for the Official 2023 Guide Statistical Annexes:
      - Standard 3: College & University Councils
      - Standard 4: Faculty Roster + Teaching Load + Summary Counters
      - Standard 6: Classrooms, Labs, Library, Offices & Sanitation
    """
    raw = opening_req.statistical_annexes_data or {}

    councils = raw.get('councils') or {}
    councils_data = {
        'college_council_rows': councils.get('college_council_rows') or [],
        'university_councils_rows': councils.get('university_councils_rows') or [],
    }

    fac_raw = raw.get('faculty') or {}
    fac_roster = fac_raw.get('roster') or []
    fac_summary = {
        'phd_full_time': _to_int(fac_raw.get('phd_full_time')),
        'phd_full_time_med_first3': _to_int(fac_raw.get('phd_full_time_med_first3')),
        'phd_full_time_med_post3': _to_int(fac_raw.get('phd_full_time_med_post3')),
        'phd_hourly_contract': _to_int(fac_raw.get('phd_hourly_contract')),
        'phd_part_time_3days': _to_int(fac_raw.get('phd_part_time_3days')),
        'clinical_faculty_count': _to_int(fac_raw.get('clinical_faculty_count')),
        'master_full_time': _to_int(fac_raw.get('master_full_time')),
        'ta_full_time': _to_int(fac_raw.get('ta_full_time')),
        'ta_required_practical': _to_int(fac_raw.get('ta_required_practical')),
        'technicians_bachelor_plus': _to_int(fac_raw.get('technicians_bachelor_plus')),
        'max_lab_students': _to_int(fac_raw.get('max_lab_students'), 20),
        'max_supervisor_weekly_hours': _to_int(fac_raw.get('max_supervisor_weekly_hours'), 18),
        'min_contract_years': _to_int(fac_raw.get('min_contract_years'), 3),
        'exclusive_university_verified': bool(fac_raw.get('exclusive_university_verified', False)),
    }

    # Auto-aggregate from detailed faculty roster rows when provided
    if fac_roster:
        r_phd_ft = 0
        r_phd_med_f3 = 0
        r_phd_med_p3 = 0
        r_phd_hourly = 0
        r_phd_pt3 = 0
        r_master_ft = 0
        r_ta_ft = 0
        r_tech = 0
        r_max_load = 0
        for row in fac_roster:
            qual = (row.get('qualification') or '').upper()
            appt = (row.get('appointment_type') or '').upper()
            rank = (row.get('academic_rank') or '').upper()
            phase = (row.get('medicine_phase') or '').upper()
            load_hrs = _to_int(row.get('weekly_load_hours'))
            if load_hrs > r_max_load:
                r_max_load = load_hrs

            if qual == 'PHD':
                if appt == 'FULL_TIME' and rank in ('PROF', 'ASSOC_PROF', 'ASST_PROF', ''):
                    r_phd_ft += 1
                    if phase == 'FIRST_3Y':
                        r_phd_med_f3 += 1
                    elif phase == 'POST_3Y':
                        r_phd_med_p3 += 1
                elif appt == 'PART_TIME_3DAYS':
                    r_phd_pt3 += 1
                elif appt in ('CONTRACT', 'VISITING'):
                    r_phd_hourly += 1
            elif qual == 'MASTER' and appt == 'FULL_TIME':
                r_master_ft += 1
            elif qual == 'TA' and appt == 'FULL_TIME':
                r_ta_ft += 1
            elif qual == 'TECHNICIAN':
                r_tech += 1

        fac_summary['phd_full_time'] = max(fac_summary['phd_full_time'], r_phd_ft)
        fac_summary['phd_full_time_med_first3'] = max(fac_summary['phd_full_time_med_first3'], r_phd_med_f3)
        fac_summary['phd_full_time_med_post3'] = max(fac_summary['phd_full_time_med_post3'], r_phd_med_p3)
        fac_summary['phd_hourly_contract'] = max(fac_summary['phd_hourly_contract'], r_phd_hourly)
        fac_summary['phd_part_time_3days'] = max(fac_summary['phd_part_time_3days'], r_phd_pt3)
        fac_summary['master_full_time'] = max(fac_summary['master_full_time'], r_master_ft)
        fac_summary['ta_full_time'] = max(fac_summary['ta_full_time'], r_ta_ft)
        fac_summary['technicians_bachelor_plus'] = max(fac_summary['technicians_bachelor_plus'], r_tech)
        if r_max_load > 0:
            fac_summary['max_supervisor_weekly_hours'] = max(fac_summary['max_supervisor_weekly_hours'], r_max_load)

    facilities_raw = raw.get('facilities') or {}
    classrooms_rows = facilities_raw.get('classrooms_rows') or []
    labs_rows = facilities_raw.get('labs_rows') or []
    facil_summary = {
        'total_classrooms': _to_int(facilities_raw.get('total_classrooms'), len(classrooms_rows)),
        'min_classroom_area_m2': _to_float(facilities_raw.get('min_classroom_area_m2')),
        'total_classroom_seats': _to_int(facilities_raw.get('total_classroom_seats')),
        'max_section_size': _to_int(facilities_raw.get('max_section_size')),
        'has_auditorium_200': bool(facilities_raw.get('has_auditorium_200', False)),
        'total_labs': _to_int(facilities_raw.get('total_labs'), len(labs_rows)),
        'min_lab_area_m2': _to_float(facilities_raw.get('min_lab_area_m2')),
        'total_lab_capacity': _to_int(facilities_raw.get('total_lab_capacity')),
        'faculty_offices_count': _to_int(facilities_raw.get('faculty_offices_count')),
        'admin_offices_count': _to_int(facilities_raw.get('admin_offices_count')),
        'library_seats': _to_int(facilities_raw.get('library_seats')),
        'library_pcs': _to_int(facilities_raw.get('library_pcs')),
        'library_staff_count': _to_int(facilities_raw.get('library_staff_count')),
        'library_specialists_count': _to_int(facilities_raw.get('library_specialists_count')),
        'student_toilets_count': _to_int(facilities_raw.get('student_toilets_count')),
        'female_separate_toilets_count': _to_int(facilities_raw.get('female_separate_toilets_count')),
        'faculty_toilets_count': _to_int(facilities_raw.get('faculty_toilets_count')),
        'has_health_clinic': bool(facilities_raw.get('has_health_clinic', False)),
        'has_mosque_prayer_room': bool(facilities_raw.get('has_mosque_prayer_room', False)),
        'lms_usage_percent': _to_float(facilities_raw.get('lms_usage_percent')),
    }

    # Auto-aggregate classroom & lab totals from rows if provided
    if classrooms_rows:
        facil_summary['total_classrooms'] = max(facil_summary['total_classrooms'], len(classrooms_rows))
        row_seats = sum(_to_int(r.get('seats')) for r in classrooms_rows)
        if row_seats:
            facil_summary['total_classroom_seats'] = max(facil_summary['total_classroom_seats'], row_seats)
        row_areas = [_to_float(r.get('area_m2')) for r in classrooms_rows if _to_float(r.get('area_m2')) > 0]
        if row_areas and facil_summary['min_classroom_area_m2'] == 0:
            facil_summary['min_classroom_area_m2'] = min(row_areas)
        row_max_sec = max((_to_int(r.get('seats')) for r in classrooms_rows), default=0)
        if row_max_sec and facil_summary['max_section_size'] == 0:
            facil_summary['max_section_size'] = row_max_sec

    if labs_rows:
        facil_summary['total_labs'] = max(facil_summary['total_labs'], len(labs_rows))
        row_lab_cap = sum(_to_int(r.get('capacity_students')) for r in labs_rows)
        if row_lab_cap:
            facil_summary['total_lab_capacity'] = max(facil_summary['total_lab_capacity'], row_lab_cap)
        row_lab_areas = [_to_float(r.get('area_m2')) for r in labs_rows if _to_float(r.get('area_m2')) > 0]
        if row_lab_areas and facil_summary['min_lab_area_m2'] == 0:
            facil_summary['min_lab_area_m2'] = min(row_lab_areas)

    return {
        'councils': councils_data,
        'faculty_roster': fac_roster,
        'faculty': fac_summary,
        'classrooms_rows': classrooms_rows,
        'labs_rows': labs_rows,
        'facilities': facil_summary,
        'has_data': bool(raw),
    }


def evaluate_faculty_and_facilities_compliance(opening_req):
    """
    Real-time Statutory Compliance & Critical Faculty Hard-Veto Evaluator (2023 Guide):
      - Standard 4 Critical Faculty Veto Rules:
          1) General programs: >= 2 full-time PhDs at Assistant Professor rank+.
          2) Medicine & Surgery (MEDICAL_SURGERY): >= 10 full-time PhDs for first 3 years
             AND >= 10 full-time PhDs for post-3 years, appointed exclusively at this university.
          3) Master's full-time <= 20% of PhD full-time.
          4) Full-time TAs >= 30% of practical need (>= 50% for Medicine & Surgery) when labs/practical required.
          5) Lab <= 20 students & supervisor load <= 18 hrs/week (when has_labs).
      - Standard 6 Physical Facilities Checks (Classrooms >=40m², Section <=40 sci / <=60 hum,
        Labs >=45m²/60m², Sanitation 1/40 students & 1/20 faculty).
    """
    annex = build_statistical_annexes_context(opening_req)
    fac = annex['faculty']
    facil = annex['facilities']
    track = opening_req.program_facility_track
    is_med_surgery = (track == OpeningRequest.ProgramFacilityTrack.MEDICAL_SURGERY)
    is_humanities = (track == OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN)

    veto_reasons = []
    faculty_warnings = []

    phd_ft = fac['phd_full_time']
    master_ft = fac['master_full_time']
    ta_ft = fac['ta_full_time']
    ta_req = fac['ta_required_practical']

    # 1. PhD Minimum Threshold (CRITICAL HARD VETO)
    if is_med_surgery:
        f3 = fac['phd_full_time_med_first3']
        p3 = fac['phd_full_time_med_post3']
        if f3 < 10 or p3 < 10:
            veto_reasons.append(
                f"فيتو حرج (الطب البشري والجراحة — مؤشر 2.1.4): يتطلب الدليل توفر (10) دكتوراه معينين للثلاث السنوات الأولى "
                f"و(10) دكتوراه لما بعد الثلاث السنوات الأولى حصراً بهذه الجامعة. المتوفر حالياً: ({f3} للأولى / {p3} لما بعدها)."
            )
        if not fac['exclusive_university_verified'] and (f3 >= 10 and p3 >= 10):
            faculty_warnings.append("يجب التحقق من تفرغ أعضاء هيئة التدريس للطب والجراحة حصراً في نفس الجامعة وعدم عملهم بأي جامعة أخرى.")
    else:
        if phd_ft < 2:
            veto_reasons.append(
                f"فيتو حرج (أعضاء هيئة التدريس — مؤشر 2.1.4): الحد الأدنى الإلزامي لا يقل عن (2) أعضاء هيئة تدريس متفرغين "
                f"حملة الدكتوراه برتبة أستاذ مساعد فأعلى في التخصص. المتوفر حالياً: ({phd_ft})."
            )

    # 2. Master's Full-Time <= 20% of PhD Full-Time
    effective_phd_base = (fac['phd_full_time_med_first3'] + fac['phd_full_time_med_post3']) if is_med_surgery else phd_ft
    master_ratio_pct = round((master_ft / effective_phd_base) * 100, 1) if effective_phd_base > 0 else (100.0 if master_ft > 0 else 0.0)
    master_ratio_ok = (master_ratio_pct <= 20.0) if effective_phd_base > 0 else (master_ft == 0)
    if not master_ratio_ok:
        veto_reasons.append(
            f"تجاوز سقف الماجستير (مؤشر 1.1.4): لا يجوز أن يزيد حملة الماجستير المتفرغين عن 20% من عدد الدكتوراه المتفرغين "
            f"(النسبة الحالية: {master_ratio_pct}% — {master_ft} ماجستير مقابل {effective_phd_base} دكتوراه)."
        )

    # 3. Full-Time TA Ratio (>= 30% general, >= 50% Medicine & Surgery)
    ta_min_pct = 50.0 if is_med_surgery else 30.0
    ta_ratio_pct = round((ta_ft / ta_req) * 100, 1) if ta_req > 0 else (100.0 if not opening_req.has_labs else 0.0)
    ta_ratio_ok = (ta_ratio_pct >= ta_min_pct) if ta_req > 0 else (not opening_req.has_labs)
    if opening_req.has_labs and ta_req > 0 and not ta_ratio_ok:
        veto_reasons.append(
            f"نقص المعيدين المثبتين (مؤشر 4.1.4): نسبة المعيدين المثبتين ({ta_ratio_pct}%) تقل عن الحد الأدنى المطلوب ({ta_min_pct:.0f}%)."
        )
    elif opening_req.has_labs and ta_req == 0 and ta_ft == 0:
        faculty_warnings.append(f"البرنامج يتطلب مختبرات ولم يُدخل بعد عدد المعيدين المثبتين والاحتياج العملي (المعيار ≥ {ta_min_pct:.0f}%).")

    # 4. Lab student cap <= 20 & supervisor load <= 18 hrs/wk
    if opening_req.has_labs:
        if fac['max_lab_students'] > 20:
            faculty_warnings.append(f"عدد الطلبة في المختبر الواحد ({fac['max_lab_students']}) يتجاوز الحد الأقصى (20 طالباً — مؤشر 5.1.4).")
        if fac['max_supervisor_weekly_hours'] > 18:
            faculty_warnings.append(f"العبء التدريسي الأسبوعي لمشرف المعمل ({fac['max_supervisor_weekly_hours']} ساعة) يتجاوز الحد الأقصى (18 ساعة/أسبوع — مؤشر 5.1.4).")

    if fac['min_contract_years'] > 0 and fac['min_contract_years'] < 3:
        faculty_warnings.append(f"مدة العقود ({fac['min_contract_years']} سنوات) أقل من المعيار الاستقراري الموصى به (≥ 3 سنوات).")

    # 5. Facilities Compliance Checks (Standard 6)
    facility_warnings = []
    max_allowed_section = 60 if is_humanities else 40
    if facil['total_classrooms'] > 0:
        if 0 < facil['min_classroom_area_m2'] < 40:
            facility_warnings.append(f"أصغر مساحة قاعة ({facil['min_classroom_area_m2']} م²) أقل من الحد الأدنى (40 م² — معيار 6-2).")
        if facil['max_section_size'] > max_allowed_section:
            facility_warnings.append(f"حجم الشعبة ({facil['max_section_size']} طالباً) يتجاوز السقف المعتمد ({max_allowed_section} طالباً للتخصص).")
    else:
        facility_warnings.append("لم تُدخل بعد بيانات قاعات التدريس في جدول المرافق (المعيار 6-2).")

    if opening_req.has_labs:
        if facil['total_labs'] == 0:
            facility_warnings.append("البرنامج يتطلب مختبرات/معامل ولم يُدخل بعد بياناتها في جدول المرافق (المعيار 6-3).")
        elif 0 < facil['min_lab_area_m2'] < 45:
            facility_warnings.append(f"أصغر مساحة مختبر ({facil['min_lab_area_m2']} م²) أقل من الحد الأدنى (45 م² لـ ≤15 طالباً أو 60 م² لـ ≤20 طالباً).")

    # Sanitation ratios (1 toilet per 40 students, 1 per 20 faculty)
    prop_cap = opening_req.proposed_capacity or max_allowed_section
    req_student_toilets = max(1, (prop_cap + 39) // 40)
    if facil['student_toilets_count'] > 0 and facil['student_toilets_count'] < req_student_toilets:
        facility_warnings.append(f"عدد دورات مياه الطلبة ({facil['student_toilets_count']}) أقل من المعيار (1 لكل 40 طالباً = {req_student_toilets} على الأقل).")
    if facil['student_toilets_count'] > 0 and facil['female_separate_toilets_count'] == 0:
        facility_warnings.append("يجب توفير دورات مياه مستقلة خاصة بالطالبات (معيار 6-13).")

    # Library specialist ratio >= 30%
    lib_spec_pct = round((facil['library_specialists_count'] / facil['library_staff_count']) * 100, 1) if facil['library_staff_count'] > 0 else 0.0
    if facil['library_staff_count'] > 0 and lib_spec_pct < 30.0:
        facility_warnings.append(f"نسبة المتخصصين بالمكتبة ({lib_spec_pct}%) تقل عن الحد الأدنى المطلوب (30% — معيار 6-5).")

    # Initial 1-Cohort Capacity Guidance (40 scientific / 60 humanities)
    initial_cohort_cap = 60 if is_humanities else 40

    return {
        'is_veto_triggered': len(veto_reasons) > 0,
        'veto_reasons': veto_reasons,
        'faculty_warnings': faculty_warnings,
        'facility_warnings': facility_warnings,
        'is_medicine_surgery': is_med_surgery,
        'is_humanities': is_humanities,
        'initial_cohort_cap': initial_cohort_cap,
        'metrics': {
            'phd_full_time': phd_ft,
            'effective_phd_base': effective_phd_base,
            'phd_med_first3': fac['phd_full_time_med_first3'],
            'phd_med_post3': fac['phd_full_time_med_post3'],
            'master_full_time': master_ft,
            'master_ratio_pct': master_ratio_pct,
            'master_ratio_ok': master_ratio_ok,
            'ta_full_time': ta_ft,
            'ta_required_practical': ta_req,
            'ta_ratio_pct': ta_ratio_pct,
            'ta_min_pct': ta_min_pct,
            'ta_ratio_ok': ta_ratio_ok,
            'lib_spec_pct': lib_spec_pct,
            'max_allowed_section': max_allowed_section,
        },
        'annex': annex,
    }


# ==============================================================================
# PHASE 3: WEIGHTED SCORING ENGINE, STD 6 REDISTRIBUTION, 80% GATE, VETO & CAPACITY
# ==============================================================================

from decimal import ROUND_HALF_UP
from apps.institutions.models import (
    OpeningEvidenceResponse,
    OpeningIndicatorResponse,
    OpeningReadinessIndicator,
)


def _q2(val):
    return Decimal(str(val)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def compute_effective_indicator_max_scores(opening_req, responses):
    """
    Computes the exact effective `max_score` for each OpeningIndicatorResponse
    applying BOTH Official 2023 Guide Standard 6 Redistribution Rules:
      Rule A: If NO sector-specific facility sub-standard (6-4 Workshops / 6-9 Farms / 6-10 Hospitals)
              is active, add +10.00 pts proportionally to Classrooms (6-2: 25 -> 35 pts, 5 -> 7 each).
      Rule B: If `has_labs=False` (6-3 Labs absent), redistribute the 25.00 Lab pts proportionally
              across all remaining active Standard 6 indicators so Standard 6 sums to EXACTLY 100.00!
    """
    FG = OpeningReadinessIndicator.FacilityGroup
    eff_map = {}
    std6_resps = []
    redistribution_notes = []

    for resp in responses:
        base = Decimal(str(resp.indicator.max_score or 0))
        eff_map[resp.pk] = base
        if resp.indicator.standard.code == 'EST-STD-6':
            std6_resps.append(resp)

    if std6_resps:
        has_sector_sub = any(
            r.indicator.facility_group in (FG.WORKSHOPS_ENG, FG.FARMS_AGRI, FG.HOSPITALS_MED)
            for r in std6_resps
        )
        has_labs_sub = any(r.indicator.facility_group == FG.LABS for r in std6_resps)

        # Rule A: +10 pts to Classrooms (6-2) when non-Engineering / non-Agri / non-Medical
        if not has_sector_sub:
            classroom_resps = [r for r in std6_resps if r.indicator.facility_group == FG.CLASSROOMS]
            cls_base_sum = sum(eff_map[r.pk] for r in classroom_resps)
            if classroom_resps and cls_base_sum > 0:
                added = Decimal('0.00')
                for idx, r in enumerate(classroom_resps):
                    if idx == len(classroom_resps) - 1:
                        delta = Decimal('10.00') - added
                    else:
                        delta = _q2((eff_map[r.pk] / cls_base_sum) * Decimal('10.00'))
                        added += delta
                    eff_map[r.pk] = _q2(eff_map[r.pk] + delta)
                redistribution_notes.append(
                    "قاعدة إعادة التوزيع (أ — المعيار 6): تمت إضافة (+10 درجات) تلقائياً إلى قاعات التدريس (6-2) "
                    "لعدم انطباق الورش الهندسية (6-4) أو المزارع الزراعية (6-9) أو المستشفيات الطبية (6-10)."
                )

        # Rule B: Redistribute 25 Lab pts across remaining Standard 6 indicators if no Labs (6-3)
        if not has_labs_sub:
            cur_sum = sum(eff_map[r.pk] for r in std6_resps)
            deficit = Decimal('100.00') - cur_sum
            if cur_sum > 0 and deficit > Decimal('0.00'):
                distributed = Decimal('0.00')
                for idx, r in enumerate(std6_resps):
                    if idx == len(std6_resps) - 1:
                        delta = deficit - distributed
                    else:
                        delta = _q2((eff_map[r.pk] / cur_sum) * deficit)
                        distributed += delta
                    eff_map[r.pk] = _q2(eff_map[r.pk] + delta)
                redistribution_notes.append(
                    f"قاعدة إعادة التوزيع (ب — المعيار 6): لعدم احتياج البرنامج لمختبرات/معامل (6-3)، "
                    f"تمت إعادة توزيع ({deficit} درجة) نسبياً على بقية مؤشرات المعيار السادس ليظل المجموع 100.00 درجة."
                )

    return eff_map, redistribution_notes


def compute_capacity_guidance(opening_req, compliance_ctx=None):
    """
    Official 2023 Program Establishment Guide Seat Capacity Calculator:
      - Initial 1-cohort opening baseline: 40 students (scientific) / 60 students (humanities & admin).
      - Faculty formula:
          * General: Full-time PhD + eligible Master (<=20% PhD) + 30% hourly-contracted PhD.
          * Medicine & Surgery: (First-3y + Post-3y PhDs) + 50% part-time (>=3 days at one uni)
            + eligible Master (<=20%) + clinical faculty, cross-checked with 50% full-time TAs for labs.
      - Cross-checked against Classrooms & Labs physical capacity.
    """
    if compliance_ctx is None:
        compliance_ctx = evaluate_faculty_and_facilities_compliance(opening_req)

    annex = compliance_ctx['annex']
    fac = annex['faculty']
    facil = annex['facilities']
    track = opening_req.program_facility_track
    Track = OpeningRequest.ProgramFacilityTrack

    is_med_surgery = (track == Track.MEDICAL_SURGERY)
    is_med_health = (track == Track.MEDICAL_HEALTH)
    is_humanities = (track == Track.HUMANITIES_ADMIN)

    initial_cohort_cap = 60 if is_humanities else 40
    ratio_per_faculty = 30 if is_humanities else (12 if is_med_surgery else (15 if is_med_health else 20))

    if is_med_surgery:
        phd_base = fac['phd_full_time_med_first3'] + fac['phd_full_time_med_post3']
        eligible_master = min(fac['master_full_time'], int(phd_base * 0.20))
        effective_faculty = (
            phd_base
            + (fac['phd_part_time_3days'] * 0.50)
            + eligible_master
            + fac['clinical_faculty_count']
        )
        faculty_formula_desc = (
            f"طب وجراحة: ({phd_base} دكتوراه متفرغ + 50%×{fac['phd_part_time_3days']} جزئي + "
            f"{eligible_master} ماجستير + {fac['clinical_faculty_count']} سريري) × {ratio_per_faculty}"
        )
    else:
        phd_base = fac['phd_full_time']
        eligible_master = min(fac['master_full_time'], int(phd_base * 0.20))
        effective_faculty = phd_base + eligible_master + (fac['phd_hourly_contract'] * 0.30)
        faculty_formula_desc = (
            f"({phd_base} دكتوراه متفرغ + {eligible_master} ماجستير متفرغ [≤20%] + "
            f"30%×{fac['phd_hourly_contract']} متعاقد بالساعة) × {ratio_per_faculty}"
        )

    faculty_cap = int(effective_faculty * ratio_per_faculty)

    # Classrooms capacity constraint
    max_sec = 60 if is_humanities else 40
    classroom_cap = facil['total_classroom_seats'] or (facil['total_classrooms'] * max_sec)

    # Labs capacity constraint (only when has_labs=True)
    lab_cap = None
    if opening_req.has_labs:
        raw_lab = facil['total_lab_capacity'] or (facil['total_labs'] * min(20, fac['max_lab_students'] or 20))
        if is_med_surgery and fac['ta_full_time'] > 0:
            # 50% full-time TA factor for medical labs
            ta_lab_cap = fac['ta_full_time'] * 20
            lab_cap = min(raw_lab, ta_lab_cap) if raw_lab > 0 else ta_lab_cap
        else:
            lab_cap = raw_lab

    constraints = []
    if faculty_cap > 0:
        constraints.append(('الكادر التدريسي', faculty_cap))
    if classroom_cap > 0:
        constraints.append(('قاعات التدريس', classroom_cap))
    if lab_cap is not None and lab_cap > 0:
        constraints.append(('المختبرات والمعامل', lab_cap))

    if constraints:
        limiting_label, calculated_cap = min(constraints, key=lambda x: x[1])
    else:
        limiting_label = 'القاعدة الابتدائية لدفعة واحدة (لم تُستكمل الجداول بعد)'
        calculated_cap = initial_cohort_cap

    # Enforce hard veto = 0 recommended opening seats
    if compliance_ctx['is_veto_triggered']:
        recommended_cap = 0
        guidance_note = (
            "محظور التوصية بسعة قبول (0 مقعد) لتفعيل الفيتو الحرج لأعضاء هيئة التدريس؛ "
            f"وبعد استيفاء الكادر تكون السعة الابتدائية المعتمدة دفعة واحدة ({initial_cohort_cap} طالباً)."
        )
    else:
        recommended_cap = max(initial_cohort_cap, calculated_cap) if calculated_cap >= initial_cohort_cap else calculated_cap
        # Initial opening rule: recommend 1 cohort minimum (40 sci / 60 hum), capped by calculated physical/faculty capacity
        if calculated_cap < initial_cohort_cap:
            guidance_note = (
                f"تنبيه: الطاقة المحسوبة ({calculated_cap} مقعداً — المحدِّد: {limiting_label}) أقل من الحد الأدنى لدفعة واحدة "
                f"({initial_cohort_cap} طالباً لهذا التخصص)."
            )
        else:
            guidance_note = (
                f"الطاقة الاستيعابية المحسوبة: ({calculated_cap} مقعداً — المحدِّد: {limiting_label})، "
                f"مع مراعاة ضابط الدفعة الابتدائية الأولى ({initial_cohort_cap} طالباً: 40 علمي / 60 إنساني)."
            )

    return {
        'initial_cohort_cap': initial_cohort_cap,
        'effective_faculty': round(effective_faculty, 2),
        'ratio_per_faculty': ratio_per_faculty,
        'faculty_formula_desc': faculty_formula_desc,
        'faculty_cap': faculty_cap,
        'classroom_cap': classroom_cap,
        'lab_cap': lab_cap,
        'limiting_label': limiting_label,
        'calculated_cap': calculated_cap,
        'recommended_cap': recommended_cap,
        'guidance_note': guidance_note,
    }


def compute_program_establishment_2023_summary(opening_req, persist=False):
    """
    Master Official 2023 Program Establishment Guide Calculation Engine:
      1) Applies Standard 6 redistribution rules (+10 to Classrooms if non-Eng/Agri/Med; 25 Lab pts if no labs).
      2) Calculates each Standard's raw score (out of 100) and weighted score = raw_score * weight_percent / 100.
      3) Calculates Grand Weighted Total out of 100.00% and checks >= 80.00% threshold.
      4) Evaluates Hard Critical Faculty Veto (from BOTH Annex counts AND Committee critical indicator marks).
      5) Computes Official Seat Capacity Guidance (40/60 + faculty/classroom/lab constraints).
      6) Optionally persists summary metrics onto OpeningRequest.
    """
    responses = list(
        opening_req.indicator_responses.select_related('indicator__standard').order_by(
            'indicator__standard__order', 'indicator__order', 'indicator__code'
        )
    )
    evidences = list(
        opening_req.evidence_responses.select_related('required_evidence__standard').order_by(
            'required_evidence__standard__order',
            'required_evidence__sub_standard_code',
            'required_evidence__order',
        )
    )
    eff_max_map, redistribution_notes = compute_effective_indicator_max_scores(opening_req, responses)
    compliance_ctx = evaluate_faculty_and_facilities_compliance(opening_req)
    capacity_ctx = compute_capacity_guidance(opening_req, compliance_ctx=compliance_ctx)

    std_eval_notes = opening_req.standard_evaluations_data or {}

    # Aggregate evidences per standard
    ev_stats_by_std = {}
    for ev in evidences:
        scode = ev.required_evidence.standard.code
        bucket = ev_stats_by_std.setdefault(scode, {'total': 0, 'available': 0, 'matched': 0, 'not_matched': 0})
        bucket['total'] += 1
        if ev.is_available:
            bucket['available'] += 1
        if ev.committee_match == OpeningEvidenceResponse.CommitteeMatch.MATCHED:
            bucket['matched'] += 1
        elif ev.committee_match == OpeningEvidenceResponse.CommitteeMatch.NOT_MATCHED:
            bucket['not_matched'] += 1

    # Aggregate indicators per standard
    standards_map = {}
    standards_ordered = []
    committee_veto_reasons = []
    scored_indicators_count = 0
    uni_filled_count = 0

    for resp in responses:
        std = resp.indicator.standard
        eff_max = eff_max_map.get(resp.pk, Decimal(str(resp.indicator.max_score or 0)))
        if std.code not in standards_map:
            ev_st = ev_stats_by_std.get(std.code, {'total': 0, 'available': 0, 'matched': 0, 'not_matched': 0})
            s_notes = std_eval_notes.get(std.code) or {}
            entry = {
                'standard': std,
                'code': std.code,
                'title': std.title,
                'weight_percent': Decimal(str(std.weight_percent or 0)),
                'effective_max_total': Decimal('0.00'),
                'raw_score': Decimal('0.00'),
                'weighted_score': Decimal('0.00'),
                'scored_count': 0,
                'total_count': 0,
                'evidences_total': ev_st['total'],
                'evidences_available': ev_st['available'],
                'evidences_matched': ev_st['matched'],
                'evidences_not_matched': ev_st['not_matched'],
                'strengths': s_notes.get('strengths', ''),
                'weaknesses': s_notes.get('weaknesses', ''),
                'overall_notes': s_notes.get('overall_notes', ''),
            }
            standards_map[std.code] = entry
            standards_ordered.append(entry)

        entry = standards_map[std.code]
        entry['effective_max_total'] += eff_max
        entry['total_count'] += 1

        if resp.university_self_status != OpeningIndicatorResponse.UniSelfStatus.PENDING:
            uni_filled_count += 1

        if resp.committee_score is not None:
            capped = min(max(Decimal('0.00'), Decimal(str(resp.committee_score))), eff_max)
            entry['raw_score'] += capped
            entry['scored_count'] += 1
            scored_indicators_count += 1

        # Critical Hard Veto triggered if committee marks a critical faculty indicator as NOT_MET or scores it 0
        if resp.indicator.is_critical_veto:
            if (
                resp.committee_verification_status == OpeningIndicatorResponse.CommitteeCheck.NOT_MET
                or (resp.committee_score is not None and Decimal(str(resp.committee_score)) <= Decimal('0.00'))
            ):
                committee_veto_reasons.append(
                    f"فيتو حرج من لجنة التقييم على المؤشر ({resp.indicator.code}): {resp.indicator.title[:95]}"
                )

    weighted_total = Decimal('0.00')
    for entry in standards_ordered:
        entry['effective_max_total'] = _q2(entry['effective_max_total'])
        entry['raw_score'] = _q2(entry['raw_score'])
        if entry['effective_max_total'] > 0:
            pct_of_std = entry['raw_score'] / entry['effective_max_total']
        else:
            pct_of_std = Decimal('0.00')
        entry['weighted_score'] = _q2(pct_of_std * entry['weight_percent'])
        entry['percent_of_standard'] = _q2(pct_of_std * Decimal('100.00'))
        weighted_total += entry['weighted_score']

    weighted_total = _q2(weighted_total)
    has_any_committee_score = scored_indicators_count > 0
    passed_80 = bool(has_any_committee_score and weighted_total >= Decimal('80.00'))

    all_veto_reasons = list(compliance_ctx['veto_reasons']) + committee_veto_reasons
    critical_veto = len(all_veto_reasons) > 0

    if critical_veto:
        verdict_code = 'HARD_VETO_BLOCKED'
        verdict_label = 'مرفوض قاطعاً (فيتو حرج — عدم استيفاء مؤشر أعضاء هيئة التدريس)'
        verdict_badge = 'danger'
        eligible_for_full_readiness = False
    elif not has_any_committee_score:
        verdict_code = 'PENDING_SCORING'
        verdict_label = 'بانتظار استكمال التقييم الرقمي من لجنة التقييم الميداني'
        verdict_badge = 'secondary'
        eligible_for_full_readiness = False
    elif passed_80:
        verdict_code = 'ELIGIBLE_FULL_READINESS'
        verdict_label = f'مؤهل للتوصية بالاستحداث (حقق {weighted_total}% ≥ 80% واجتاز الفيتو الحرج)'
        verdict_badge = 'success'
        eligible_for_full_readiness = True
    else:
        verdict_code = 'BELOW_80_THRESHOLD'
        verdict_label = f'غير مؤهل للجاهزية التامة ({weighted_total}% أقل من عتبة 80% المعتمدة)'
        verdict_badge = 'warning'
        eligible_for_full_readiness = False

    if persist:
        opening_req.weighted_total_score = weighted_total if has_any_committee_score else None
        opening_req.passed_80_threshold = passed_80
        opening_req.critical_faculty_veto_triggered = critical_veto
        opening_req.calculated_capacity_guidance = capacity_ctx['recommended_cap']
        opening_req.save(update_fields=[
            'weighted_total_score',
            'passed_80_threshold',
            'critical_faculty_veto_triggered',
            'calculated_capacity_guidance',
            'updated_at',
        ])

    return {
        'effective_max_map': eff_max_map,
        'redistribution_notes': redistribution_notes,
        'standards_rows': standards_ordered,
        'weighted_total_score': weighted_total,
        'has_any_committee_score': has_any_committee_score,
        'scored_indicators_count': scored_indicators_count,
        'total_indicators_count': len(responses),
        'uni_filled_count': uni_filled_count,
        'evidences_total': len(evidences),
        'evidences_available': sum(1 for e in evidences if e.is_available),
        'evidences_matched': sum(1 for e in evidences if e.committee_match == OpeningEvidenceResponse.CommitteeMatch.MATCHED),
        'passed_80_threshold': passed_80,
        'critical_faculty_veto_triggered': critical_veto,
        'all_veto_reasons': all_veto_reasons,
        'eligible_for_full_readiness': eligible_for_full_readiness,
        'verdict_code': verdict_code,
        'verdict_label': verdict_label,
        'verdict_badge': verdict_badge,
        'compliance': compliance_ctx,
        'capacity': capacity_ctx,
        'overall_strengths': (std_eval_notes.get('OVERALL') or {}).get('strengths', ''),
        'overall_weaknesses': (std_eval_notes.get('OVERALL') or {}).get('weaknesses', ''),
    }
