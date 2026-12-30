/**
 * CAQA Smart Auto-Fill Assistant — Phase 2 Adapters
 * التخصيص العميق لدورة استحداث البرامج (دليل مايو 2023م) ونظام ضمان الجودة الداخلي (قرار 16/2020).
 */
(function () {
    'use strict';

    if (!window.CAQASmartAutofill) return;

    function dispatch(el) {
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function setVal(el, val) {
        if (el.type === 'checkbox') {
            el.checked = Boolean(val);
        } else {
            el.value = String(val);
        }
        dispatch(el);
        return true;
    }

    function pickOption(el, preferredValues) {
        const opts = Array.from(el.options || []).filter(o => !o.disabled && o.value !== '');
        if (!opts.length) return false;
        for (const pref of preferredValues) {
            const match = opts.find(o => o.value.toUpperCase() === pref.toUpperCase());
            if (match) {
                el.value = match.value;
                dispatch(el);
                return true;
            }
        }
        el.value = opts[0].value;
        dispatch(el);
        return true;
    }

    // =========================================================================
    // 1. Program Establishment 2023 Cycle Adapter ('opening')
    // =========================================================================
    window.CAQASmartAutofill.registerCycleAdapter('opening', {
        fillField: function (el, preset, ctx, idx) {
            const name = (el.name || '').trim();
            const lower = name.toLowerCase();
            const tone = preset.tone || 'good';
            const ratio = preset.ratio || 0.85;
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const col = (ctx.entity && ctx.entity.college_name) || 'كلية الحاسوب وتكنولوجيا المعلومات';
            const gov = (ctx.entity && ctx.entity.institution_governorate) || 'أمانة العاصمة — صنعاء';
            const pres = (ctx.people && ctx.people.president) || 'أ.د. رئيس الجامعة';
            const dean = (ctx.people && ctx.people.dean) || 'أ.د. عميد الكلية';
            const faculty = (ctx.people && ctx.people.faculty_samples) || ['أ.د. عبدالله المعمري', 'د. خالد الشامي'];
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const acYear = (ctx.dates && ctx.dates.academic_year) || '2026/2027';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '2026';
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';
            const plus30 = (ctx.dates && ctx.dates.plus_30) || '2027-01-25';
            const plus180 = (ctx.dates && ctx.dates.plus_180) || '2027-06-24';

            // --- A. Opening Request Creation (dashboard.html) ---
            const exactOpeningMap = {
                'proposed_name': 'بكالوريوس هندسة البرمجيات والأنظمة الذكية',
                'proposed_code': `PRG-${year}-${ref}`,
                'specialization_field': 'علوم الحاسوب وهندسة البرمجيات والذكاء الاصطناعي',
                'academic_year': acYear,
                'proposed_capacity': tone === 'excellent' ? 60 : (tone === 'good' ? 50 : 40),
                'bank_guarantee_amount': tone === 'weak' ? 10000000 : 50000000,
                'declared_capital_amount': tone === 'weak' ? 50000000 : 250000000,
                'bank_guarantee_bank_name': 'البنك المركزي اليمني / بنك التضامن الإسلامي',
                'bank_guarantee_number': `BG-CAQA-${year}-${ref}`,
                'evaluation_fee_amount': 500000,
                'approved_seat_capacity': tone === 'excellent' ? 60 : 50,
                'field_recommended_capacity': tone === 'excellent' ? 60 : 50,
                'initial_license_number': `MOHE-INIT-${year}-${ref}`,
                'ministerial_license_number': `MOHE-FINAL-${year}-${ref}`,
                'admissions_portal_code': `UAP-YE-${year}-${ref}`,
                'dean_decree_ref': `مذكرة عميد الكلية رقم (${ref}/${year})`,
                'president_decree_ref': `قرار رئيس الجامعة رقم (${ref}/${year})`,
                'board_decree_ref': `قرار مجلس الاعتماد رقم (${ref}/${year})`,
                'supreme_council_decree_ref': `محضر المجلس الأعلى رقم (${ref}/${year})`,
                'initial_license_date': today,
                'initial_license_expiry_date': plus180,
                'ministerial_license_date': today,
                'visit_date': (ctx.dates && ctx.dates.plus_5) || today,
                'visit_end_date': (ctx.dates && ctx.dates.plus_7) || today,
                'visit_schedule_notes': 'اليوم الأول: الجلسة الافتتاحية وفحص الوثائق والخطط الدراسية. اليوم الثاني: معاينة القاعات والمعامل والمكتبة ومقابلة الكادر المتفرغ وإعداد التوصية بالسعة الاستيعابية.',
                'visit_plan_facilities_targets': 'القاعات الدراسية المخصصة، المعامل والمختبرات التخصصية، المكتبة الرقمية والورقية، مكاتب أعضاء هيئة التدريس، والمرافق المساندة.',
                'visit_plan_interviews_targets': 'رئيس الجامعة، عميد الكلية، رئيس القسم العلمي، أعضاء هيئة التدريس المتفرغون، ومسؤول وحدة ضمان الجودة.',
                'dg_technical_review_notes': 'تمت المراجعة الفنية السريعة لتقرير اللجنة الميدانية والتحقق من النتيجة الموزونة (≥ 80%) واستيفاء الكادر التدريسي دون فيتو، والملف مكتمل وجاهز للرفع لرئيس ومجلس الإدارة.',
                'meeting_date': (ctx.dates && ctx.dates.plus_3) || today,
                'location': `${inst} — ${col} (${gov})`,

                // --- B. Table 1: Institution & College Data (tables_2023.html) ---
                't1_institution_name': inst,
                't1_institution_type': 'جامعة حكومية / أهلية مرخصة رسمياً',
                't1_hq_location': gov,
                't1_address': `${gov} — الحرم الجامعي الرئيسي`,
                't1_phone': '01-464310',
                't1_email': 'info@university.edu.ye',
                't1_website': 'https://su.edu.ye',
                't1_decree_ref': `قرار الإنشاء الجمهوري والترخيص النهائي رقم (1/${year})`,
                't1_initial_license_ref': `ترخيص وزاري سارٍ رقم (MOHE-${year}-01)`,
                't1_college_name_and_date': `${col} — تأسست عام 2005م`,
                't1_owner_name': `رئاسة ومجلس أمناء ${inst}`,
                't1_owner_nationality': 'يمني',
                't1_owning_entity': 'الجمهورية اليمنية — قطاع التعليم العالي',
                't1_board_of_trustees': `مجلس أمناء ومجلس جامعة ${inst} المعتمد وفق القانون`,

                // --- C. Table 2: University President ---
                't2_full_name': pres,
                't2_nationality': 'يمني',
                't2_qualification': 'دكتوراه (PhD)',
                't2_academic_rank': 'أستاذ دكتور (بروفيسور)',
                't2_appointment_date': '2022-01-15',
                't2_decree_ref': `قرار تعيين رقم (14/2022)`,
                't2_issuing_authority': 'رئاسة مجلس الوزراء / وزارة التعليم العالي',
                't2_office_phone_fax': '01-464311',
                't2_personal_phone': '777100200',
                't2_email': 'president@university.edu.ye',
                't2_committee_notes': 'بيانات قيادة الجامعة مستوفاة وموثقة بالقرارات الرسمية.',

                // --- D. Table 3: Program Specifications ---
                't3_program_name_and_degree': 'بكالوريوس هندسة البرمجيات والأنظمة الذكية',
                't3_college_name': col,
                't3_study_system': 'نظام الساعات المعتمدة (فصلي)',
                't3_total_credit_hours': 132,
                't3_study_years': 4,
                't3_total_duration': '4 سنوات دراسية (8 فصول)',
                't3_study_language': 'العربية والإنجليزية',
                't3_delivery_mode': 'تعليم حضوري منتظم',
                't3_admission_prerequisite': 'شهادة الثانوية العامة (القسم العلمي)',
                't3_admission_grade': '80% فأعلى',
                't3_expected_start_year': acYear,
                't3_execution_location': `${inst} — مبنى ${col}`,
                't3_degree_granting_authority': inst,
                't3_program_owning_authority': col,
                't3_servicing_departments': 'قسم علوم الحاسوب، قسم نظم المعلومات، قسم الرياضيات والعلوم الأساسية',
                't3_target_professions': 'مهندس برمجيات، مطوّر أنظمة ذكاء اصطناعي، مهندس بيانات، محلل نظم',
                't3_target_qualification_levels': 'المستوى السادس — الإطار الوطني للمؤهلات (بكالوريوس)',
                't3_college_council_members': `${dean} ورؤساء الأقسام العلمية وممثلو أعضاء هيئة التدريس`,
                't3_university_councils_approvals': `موافقة مجلس القسم ومجلس الكلية ومجلس الجامعة بالمحضر رقم (${ref}/${year})`,
                't3_context_and_market_survey': 'أثبتت دراسة احتياجات سوق العمل المحلي والإقليمي طلباً متزايداً بنسبة 45% على خريجي هندسة البرمجيات والأنظمة الذكية.',
                't3_committee_notes': 'توصيف البرنامج والخطة الدراسية متوافقان مع معايير NARS الوطنية.',

                // --- E. Table 4: Department Chair ---
                't4_full_name': faculty[0] || dean,
                't4_nationality': 'يمني',
                't4_qualification': 'دكتوراه في علوم الحاسوب',
                't4_academic_rank': 'أستاذ مشارك',
                't4_exact_specialization': 'هندسة البرمجيات والذكاء الاصطناعي',
                't4_appointment_date': '2024-09-01',
                't4_decree_ref': `قرار تكليف رقم (88/2024)`,
                't4_issuing_authority': `رئاسة ${inst}`,
                't4_office_phone_fax': '01-464325',
                't4_personal_phone': '777300400',
                't4_email': 'dept.chair@university.edu.ye',
                't4_committee_notes': 'رئيس القسم متخصص ومتفرغ بالكامل ومستوفٍ لشروط الدليل.',

                // --- F. Faculty KPIs (Veto-Aware!) ---
                'fac_phd_full_time': tone === 'excellent' ? 6 : (tone === 'good' ? 3 : 1),
                'fac_master_full_time': tone === 'weak' ? 5 : 1,
                'fac_ta_full_time': tone === 'excellent' ? 5 : (tone === 'good' ? 3 : 1),
                'fac_ta_required_practical': 5,
                'fac_technicians_bachelor_plus': tone === 'weak' ? 0 : 4,
                'fac_phd_part_time_3days': 2,
                'fac_phd_hourly_contract': 1,
                'fac_contract_years': tone === 'weak' ? 1 : 3,
                'fac_min_contract_years': tone === 'weak' ? 1 : 2,
                'fac_weekly_load_hours': 12,
                'fac_max_lab_students': 20,
                'fac_max_supervisor_weekly_hours': 14,
                'fac_phd_full_time_med_first3': tone === 'weak' ? 4 : 12,
                'fac_phd_full_time_med_post3': tone === 'weak' ? 4 : 12,
                'fac_clinical_faculty_count': tone === 'weak' ? 2 : 10,
                'fac_exclusive_university_verified': tone !== 'weak',

                // --- G. Facilities KPIs ---
                'facil_total_classrooms': tone === 'weak' ? 2 : 8,
                'facil_total_classroom_seats': tone === 'weak' ? 60 : 360,
                'facil_min_classroom_area_m2': tone === 'weak' ? 25 : 65,
                'facil_max_section_size': 40,
                'facil_total_labs': tone === 'weak' ? 1 : 4,
                'facil_total_lab_capacity': tone === 'weak' ? 15 : 140,
                'facil_min_lab_area_m2': tone === 'weak' ? 25 : 70,
                'facil_library_seats': 120,
                'facil_library_pcs': 30,
                'facil_library_staff_count': 6,
                'facil_library_specialists_count': 3,
                'facil_lms_usage_percent': tone === 'excellent' ? 90 : (tone === 'good' ? 80 : 30),
                'facil_faculty_offices_count': 12,
                'facil_admin_offices_count': 6,
                'facil_student_toilets_count': 16,
                'facil_female_separate_toilets_count': 8,
                'facil_faculty_toilets_count': 4,
                'facil_has_auditorium_200': tone !== 'weak',
                'facil_has_health_clinic': tone !== 'weak',
                'facil_has_mosque_prayer_room': true,

                // --- H. Annex Add-Row Forms ---
                'uc_council_name': `مجلس جامعة ${inst}`,
                'uc_decision_ref': `قرار رقم (${ref}/${year})`,
                'uc_decision_date': today,
                'uc_summary': 'الموافقة الرسمية على استحداث البرنامج واعتماد خطته الدراسية وموازنته التشغيلية.',
                'cc_name': faculty[1] || 'أ.د. عضو مجلس الكلية',
                'cc_degree': 'دكتوراه',
                'cc_position': 'رئيس قسم علمي',
                'cc_specialization': 'علوم الحاسوب وهندسة البرمجيات',
                'fac_name': faculty[idx % faculty.length] || 'د. عضو هيئة تدريس',
                'fac_qualification': 'دكتوراه (PhD)',
                'fac_academic_rank': 'أستاذ مشارك',
                'fac_specialization': 'الذكاء الاصطناعي وهندسة البرمجيات',
                'cls_name': `قاعة المحاضرات الكبرى (${(idx % 5) + 1})`,
                'cls_seats': 45,
                'cls_area_m2': 72,
                'cls_equipment_notes': 'سبورة ذكية، جهاز عرض بيانات، تكييف وتهوية، وتغطية إنترنت.',
                'lab_name': `معمل البرمجة والذكاء الاصطناعي (${(idx % 4) + 1})`,
                'lab_capacity_students': 35,
                'lab_area_m2': 80,
                'lab_equipment_status': 'مجهز بالكامل بأجهزة حديثة وشبكة عالية السرعة واشتراطات السلامة.',
            };

            if (Object.prototype.hasOwnProperty.call(exactOpeningMap, name)) {
                return setVal(el, exactOpeningMap[name]);
            }

            // --- I. Dynamic Indicator & Evidence Fields (evaluation_2023.html & detail.html) ---
            if (lower.startsWith('c_score_')) {
                const maxV = parseFloat(el.max || '10');
                const score = Number((maxV * ratio).toFixed(2));
                return setVal(el, Math.min(maxV, Math.max(0, score)));
            }
            if (/^t_(doc|obs|ind|grp)_/.test(lower)) {
                return setVal(el, tone !== 'weak' || lower.startsWith('t_doc_'));
            }
            if (lower.startsWith('c_ref_') || lower.startsWith('ev_ref_')) {
                return setVal(el, `مرفق-${year}-${(idx + 1)}`);
            }
            if (lower.startsWith('c_note_') || lower.startsWith('uni_note_') || lower.startsWith('ev_cnote_') || lower.startsWith('dnote_') || lower.startsWith('cnote_')) {
                const txt = tone === 'weak'
                    ? 'يوجد قصور جزئي يستدعي استكمال التوثيق وتحديث الشاهد المرفق.'
                    : 'مستوفٍ وموثّق بشواهد رسمية معتمدة ومطابق لمتطلبات دليل الاستحداث 2023م.';
                return setVal(el, txt);
            }
            if (lower.startsWith('ev_title_')) {
                return setVal(el, `وثيقة شاهد رسمي للاستحداث — رقم (${idx + 1})`);
            }
            if (lower.startsWith('uni_st_') || lower.startsWith('ev_avail_') || lower.startsWith('resp_')) {
                return pickOption(el, tone === 'weak' ? ['PARTIALLY_AVAILABLE', 'NOT_AVAILABLE', 'PARTIAL', 'NOT_MET'] : ['AVAILABLE', 'MET', 'FULLY_MET', 'YES']);
            }
            if (lower.startsWith('ev_match_') || lower.startsWith('desk_') || lower.startsWith('comm_')) {
                return pickOption(el, tone === 'weak' ? ['NOT_MATCHED', 'NEEDS_COMPLETION', 'NOT_MET', 'DEFICIENT', 'REJECTED'] : ['MATCHED', 'VERIFIED_MET', 'MET', 'VERIFIED', 'ACCEPTED', 'FULLY_MET']);
            }
            if (name === 'board_recommendation') {
                return pickOption(el, tone === 'weak' ? ['NOT_READY_REJECT', 'CONDITIONAL_READINESS', 'POSTPONE', 'REJECT'] : ['FULL_READINESS', 'APPROVE', 'APPROVED', 'CONDITIONAL_READINESS']);
            }
            if (name === 'decline_reason') {
                return setVal(el, tone === 'weak' ? 'سبق لي العمل كأستاذ متعاون لدى نفس الكلية خلال العام الماضي.' : '');
            }
            if (name === 'has_labs') {
                return setVal(el, true);
            }
            if (['bank_guarantee_verified', 'legal_status_verified', 'market_saturation_checked', 'national_plan_aligned', 'auto_register_entity', 'coi_declared'].includes(name)) {
                return setVal(el, name === 'coi_declared' ? true : (tone !== 'weak'));
            }

            return false; // Let core engine handle remaining generic fields
        },
    });

    // =========================================================================
    // 2. Internal Quality Assurance Hub Adapter ('internal_qa' — Decision 16/2020)
    // =========================================================================
    window.CAQASmartAutofill.registerCycleAdapter('internal_qa', {
        fillField: function (el, preset, ctx, idx) {
            const name = (el.name || '').trim();
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const prog = (ctx.entity && ctx.entity.program_name) || 'بكالوريوس الذكاء الاصطناعي';
            const qo = (ctx.people && ctx.people.quality_officer) || 'أ.د. عميد مركز ضمان الجودة';
            const faculty = (ctx.people && ctx.people.faculty_samples) || [];
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';
            const plus180 = (ctx.dates && ctx.dates.plus_180) || '2027-06-24';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '16';

            const qaMap = {
                'center_name': `مركز التطوير الأكاديمي وضمان الجودة — ${inst}`,
                'director_name': qo,
                'establishment_decree_number': 'قرار مجلس الجامعة رقم (16) لسنة 2020م',
                'establishment_date': '2020-09-01',
                'unit_academic_accreditation_active': true,
                'unit_academic_accreditation_head': faculty[0] || 'د. محمد علي الشامي',
                'unit_measurement_evaluation_active': true,
                'unit_measurement_evaluation_head': faculty[1] || 'د. سلوى أحمد المتوكل',
                'unit_training_development_active': true,
                'unit_training_development_head': faculty[2] || 'د. خالد يحيى المعمري',
                'unit_studies_research_active': true,
                'unit_studies_research_head': faculty[3] || 'د. نادية حسن الأصبحي',
                'unit_info_systems_db_active': true,
                'unit_info_systems_db_head': 'م. طارق عبدالله العنسي',

                // PILO Matrix (ص41)
                'code': `ILO-K${(idx % 9) + 1}`,
                'statement': `يُظهر الخريج إتقاناً للمعارف التخصصية والمهارات التطبيقية الحديثة في (${prog}) وتوظيفها في حل مشكلات واقعية وفق المعايير الوطنية.`,
                'teaching_strategies': 'المحاضرات التفاعلية، التعلم القائم على المشاريع (PBL)، التطبيقات المخبرية، وحلقات النقاش العلمية.',
                'assessment_methods': 'الاختبارات التحريرية والعملية، تقييم مشاريع التخرج بسلالم التقدير (Rubrics)، والعروض التقنية.',
                'mapped_courses': 'CS101, CS204, AI301, AI410, AI499',

                // 7-Column Improvement Plan (ص51)
                'standard_field': 'المعيار الرابع: التعليم والتعلم وتطوير المخرجات ومصادر المختبرات',
                'weakness_point': 'الحاجة لزيادة ساعات التدريب العملي الميداني وتحديث جزء من تجهيزات المعمل التخصصي.',
                'required_improvement': 'تحديث التجهيزات المخبرية بنسبة 100% وإدراج مساق تدريب ميداني إلزامي بالشراكة مع قطاع سوق العمل.',
                'implementation_activities': 'إعداد المواصفات الفنية، توريد الأجهزة، توقيع 3 اتفاقيات تدريب ميداني، وتقييم أثر التنفيذ بنهاية الفصل.',
                'responsible_party': `عمادة الكلية ووحدة ضمان الجودة ومركز التطوير — ${inst}`,
                'required_resources': 'اعتماد مالي من موازنة التطوير + دعم فني من وحدة تقنية المعلومات بالجامعة.',
                'target_timeframe': 'فصلان دراسيان (6 أشهر)',
                'performance_indicator': 'نسبة إنجاز التجهيز ≥ 95% ومعدل رضا الطلبة عن التدريب العملي ≥ 85%.',
                'start_date': today,
                'end_date': plus180,
            };

            if (Object.prototype.hasOwnProperty.call(qaMap, name)) {
                return setVal(el, qaMap[name]);
            }
            if (name === 'status') {
                return pickOption(el, preset.tone === 'excellent' ? ['COMPLETED', 'IN_PROGRESS'] : ['IN_PROGRESS', 'PLANNED']);
            }
            if (name === 'domain') {
                return pickOption(el, ['KNOWLEDGE', 'COGNITIVE', 'PRACTICAL', 'GENERAL']);
            }
            return false;
        },
    });
})();
