/**
 * CAQA Smart Auto-Fill Assistant — Phase 4 Adapters
 * تغطية جميع الدورات الأخرى في النظام:
 *  - دورة التحسين المستمر والمتابعة السنوية والرقابة الميدانية (surveillance)
 *  - دورة التظلمات والطعون المستقلة (grievances)
 *  - دورة الشكاوى الرسمية ضد المؤسسات المعتمدة (complaints)
 *  - إدارة المعايير الوطنية (standards)
 *  - السياسات والتعاميم والترشيحات السيادية والمركز الإعلامي وجلسات المجلس (decisions)
 *  - الملف الشخصي والوثائق والتدريب وتذاكر الدعم (profile / general)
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
            const found = opts.find(o => o.value.toUpperCase() === pref.toUpperCase());
            if (found) {
                el.value = found.value;
                dispatch(el);
                return true;
            }
        }
        el.value = opts[0].value;
        dispatch(el);
        return true;
    }

    // 1. Surveillance & Continuous Improvement (6-Stage Cycle + CIP/AMR)
    window.CAQASmartAutofill.registerCycleAdapter('surveillance', {
        fillField: function (el, preset, ctx) {
            const name = (el.name || '').trim();
            const tone = preset.tone || 'good';
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const prog = (ctx.entity && ctx.entity.program_name) || 'البرنامج المعتمد';
            const qo = (ctx.people && ctx.people.quality_officer) || 'د. مسؤول الجودة';
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '4026';
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';
            const plus30 = (ctx.dates && ctx.dates.plus_30) || today;
            const plus180 = (ctx.dates && ctx.dates.plus_180) || today;

            const map = {
                'deficiency_title': 'تحديث تجهيزات المختبرات التخصصية ورفع مؤشر النشر العلمي',
                'gap_description': `فجوة تطويرية مرصودة في تقرير المراجعة النهائي لـ (${prog} — ${inst}) تتطلب استكمال تحديث البرمجيات المخبرية وتوثيق استبيانات الخريجين.`,
                'standard_reference': 'المعيار السادس (المرافق والتجهيزات) والمعيار الثامن (التحسين المستمر)',
                'plan_title': `خطة التحسين المستمر والتصحيح السنوية — ${prog} (${year})`,
                'corrective_activity': 'توريد وتحديث تجهيزات المعمل التخصصي وتنفيذ ورشة مراجعة مخرجات التعلم مع أرباب العمل.',
                'corrective_actions_matrix': '1. تحديث أجهزة المعمل (خلال 60 يوماً).\n2. قياس رضا الخريجين وأرباب العمل (خلال 90 يوماً).\n3. رفع تقرير الإغلاق والشواهد للمجلس.',
                'kpi_measure': 'اكتمال التحديث المخبري ≥ 95% وتوثيق تقارير قياس مخرجات التعلم بنسبة 100%.',
                'responsible_person': qo,
                'department': 'مركز التطوير الأكاديمي وضمان الجودة والكلية المعنية',
                'budget_allocated': 2500000,
                'due_date': plus180,
                'plan_due_date': plus180,
                'visit_date': plus30,
                'meeting_date': plus30,
                'year_number': 1,
                'reporting_period': `التقرير السنوي للعام الأكاديمي ${(ctx.dates && ctx.dates.academic_year) || '2026/2027'}`,
                'reporting_frequency_months': 6,
                'grace_days': 30,
                'extension_days': 60,
                'implementation_timeframe': '6 أشهر (فصلان دراسيان)',
                'progress_summary': `أُنجزت الأنشطة التصحيحية لـ (${prog}) بنسبة تفوق 92% مع توثيق كامل الشواهد ومحاضر التنفيذ.`,
                'key_achievements': 'تحديث المعامل بالكامل، اعتماد 3 اتفاقيات تدريب ميداني، ورفع معدل توظيف الخريجين.',
                'quality_improvements_achieved': 'إغلاق كافة الفجوات المجدولة وتفعيل آليات التغذية الراجعة الدورية.',
                'challenges_notes': 'بعض التأخير البسيط في توريد المراجع الأجنبية وقد تمت معالجته عبر قواعد البيانات الرقمية.',
                'desk_review_notes': 'تم فحص تقارير التقدم والشواهد مكتبياً وتبينت الجدية والالتزام الكامل بالجدول الزمني.',
                'field_audit_report': `أثبتت الزيارة الميدانية التحققية في (${inst}) تنفيذ جميع بنود خطة التحسين على أرض الواقع ومطابقتها للمعايير الوطنية.`,
                'findings_verified_progress': 'تم التحقق الميداني من إغلاق الفجوات المرصودة وتوافر الشواهد الأصلية.',
                'remaining_gaps': tone === 'excellent' ? 'لا توجد فجوات متبقية (إغلاق كامل 100%).' : 'ملاحظات تطويرية ثانوية تتابع ضمن التقرير السنوي القادم.',
                'final_decree_number': `CAQA-SURV-${year}-${ref}`,
                'coi_declared': true,
                'acknowledge_coi': true,
            };
            if (Object.prototype.hasOwnProperty.call(map, name)) return setVal(el, map[name]);
            if (['compliance_result', 'final_outcome', 'council_decision_action', 'review_action', 'secretariat_recommendation'].includes(name)) {
                return pickOption(el, tone === 'mixed' ? ['PARTIAL', 'EXTEND', 'WARN'] : ['COMPLIANT', 'LIFT_CONDITIONS', 'APPROVE', 'MAINTAIN', 'CLOSED']);
            }
            return false;
        },
    });

    // 2. Grievances & Independent Appeals (grievances)
    window.CAQASmartAutofill.registerCycleAdapter('grievances', {
        fillField: function (el, preset, ctx) {
            const name = (el.name || '').trim();
            const tone = preset.tone || 'good';
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const prog = (ctx.entity && ctx.entity.program_name) || 'البرنامج الأكاديمي';
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '7026';

            const map = {
                'petition_summary': `تظلم رسمي مسبب مقدّم من (${inst}) خلال المهلة القانونية (30 يوماً) بشأن قرار تقييم (${prog}) مع إرفاق الوثائق والشواهد النظامية المؤيدة.`,
                'justification': 'وجود شواهد إضافية موثقة ومبررات إجرائية تستدعي إعادة مراجعة احتساب درجة المعيار المعني من قِبل لجنة تظلمات مستقلة.',
                'evidence_summary': 'مرفق نسخة القرار المطعون فيه، شواهد التوثيق المعتمدة، ومحضر مجلس الكلية والجامعة.',
                'fee_receipt_number': `CBY-GRV-${year}-${ref}`,
                'deadline_verified': true,
                'standing_verified': true,
                'documents_complete': true,
                'confirmed': true,
                'coi_statement': 'أُقرّ بعدم مشاركتي في فريق التقييم السابق وبعدم وجود أي تضارب مصالح مباشر أو غير مباشر مع الجامعة المتظلمة.',
                'legal_notes': 'استوفى التظلم الشروط الشكلية والمهلة القانونية (30 يوماً) والصفة النظامية وسداد الرسم المالي.',
                'committee_findings_report': `بعد فحص ملف التظلم والوثائق المرفقة من (${inst}) ومقارنتها بتقرير المراجعة، تبيّن وجاهة المبررات المقدمة جزئياً/كلياً.`,
                'reasoned_opinion': 'توصي لجنة التظلمات المستقلة بإحالة النتيجة لمجلس الإدارة للبت النهائي وفق اللائحة.',
                'final_decree_number': `CAQA-GRV-DEC-${year}-${ref}`,
                'refund_voucher_number': `RFND-GRV-${year}-${ref}`,
                'refund_notes': 'تم تنفيذ رد رسم التظلم للجامعة بالكامل استناداً لقرار مجلس الإدارة بقبول التظلم.',
            };
            if (Object.prototype.hasOwnProperty.call(map, name)) return setVal(el, map[name]);
            if (['committee_recommendation', 'recommendation', 'council_final_outcome', 'vote_choice'].includes(name)) {
                return pickOption(el, tone === 'mixed' ? ['PARTIALLY_UPHELD', 'MODIFY'] : ['UPHELD', 'ACCEPT', 'APPROVE']);
            }
            return false;
        },
    });

    // 3. Official Complaints against Accredited Institutions (complaints)
    window.CAQASmartAutofill.registerCycleAdapter('complaints', {
        fillField: function (el, preset, ctx) {
            const name = (el.name || '').trim();
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const userFull = (ctx.user && ctx.user.full_name) || 'مقدّم الشكوى الرسمي';
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '8026';

            const map = {
                'complainant_full_name': userFull,
                'complainant_contact_email': (ctx.user && ctx.user.email) || 'complainant@caqa.edu.ye',
                'complainant_contact_phone': (ctx.user && ctx.user.phone) || '777555444',
                'subject': `شكوى رسمية حول التزام (${inst}) بمعايير التجهيزات المخبرية والجداول المعتمدة`,
                'description': 'لوحظ تكدّس في بعض الشعب العملية وتأخر في تحديث جزء من الأجهزة المخبرية مقارنةً بالمعايير المعتمدة في شهادة الاعتماد، ونرجو التحقق الميداني.',
                'institution_reply_text': `توضّح (${inst}) أنه تم تقسيم الشعب العملية إلى مجموعات أصغر وتوريد الدفعة الجديدة من الأجهزة المخبرية، مرفق محاضر التوريد والجداول المعدّلة.`,
                'council_decision_decree': `CAQA-CMP-${year}-${ref}`,
                'council_decision_notes': 'اطّلع المجلس على تقرير لجنة تقصّي الحقائق ورد المؤسسة، وقرّر الإلزام باستكمال المعالجة ومتابعتها ضمن الزيارة الدورية القادمة.',
                'keep_complainant_confidential': true,
            };
            if (Object.prototype.hasOwnProperty.call(map, name)) return setVal(el, map[name]);
            return false;
        },
    });

    // 4. National Standards Management (standards)
    window.CAQASmartAutofill.registerCycleAdapter('standards', {
        fillField: function (el, preset, ctx) {
            const name = (el.name || '').trim();
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '90';
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';

            const map = {
                'code': `STD-${year}-${ref}`,
                'version_number': `${year}.1`,
                'adoption_decree': `قرار مجلس الاعتماد الأكاديمي رقم (${ref}) لسنة ${year}م`,
                'effective_date': today,
                'weight_percentage': 10,
                'weight_percent': 10,
                'max_score': 10,
                'passing_score_threshold': 70,
                'conditional_score_threshold': 40,
                'sub_standard_code': `1-${ref}`,
                'sub_standard_title': 'معيار فرعي معتمد ضمن الإطار الوطني للجودة',
                'suggested_evidences': 'الوثائق الرسمية المعتمدة، محاضر المجالس، تقارير القياس، وسجلات التحقق الميداني.',
                'changelog': `تحديث الأوزان والمؤشرات والشواهد المرجعية لتتوافق مع أدلة مجلس الاعتماد الأكاديمي (${year}).`,
                'governing_regulation_ref': `اللائحة التنظيمية الوطنية لمعايير الاعتماد (${year})`,
                'is_active': true,
                'is_mandatory': true,
            };
            if (Object.prototype.hasOwnProperty.call(map, name)) return setVal(el, map[name]);
            return false;
        },
    });

    // 5. Decisions: Policies, Circulars, Board Nominations, External Notices, Media Center
    window.CAQASmartAutofill.registerCycleAdapter('decisions', {
        fillField: function (el, preset, ctx) {
            const name = (el.name || '').trim();
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const prog = (ctx.entity && ctx.entity.program_name) || 'بكالوريوس الذكاء الاصطناعي';
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '5026';
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';

            const map = {
                'decree_number': `CAQA-DEC-${year}-${ref}`,
                'decree_reference': `قرار رسمي رقم (${ref}/${year})`,
                'decree_date': today,
                'effective_date': today,
                'circular_number': `CIRC-CAQA-${year}-${ref}`,
                'academic_rank': 'أستاذ دكتور (بروفيسور)',
                'current_institution': inst,
                'graduation_year': 2008,
                'cv_summary': 'خبرة أكاديمية وإدارية تزيد عن 18 عاماً في ضمان جودة التعليم العالي والاعتماد الأكاديمي والتحكيم الدولي.',
                'headline': `مجلس الاعتماد الأكاديمي يعلن نتائج واعتمادات جديدة للعام ${year}م — ${inst}`,
                'summary': `أعلن مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي استيفاء (${prog} — ${inst}) لكافة المعايير الوطنية وإدراجه في السجل الوطني العام وتفعيل رمز التحقق الرقمي QR.`,
                'full_body': `أصدر مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي قراره الرسمي بشأن (${prog} — ${inst}) بعد استكمال مراحل المراجعة المكتبية والزيارة الميدانية، وتم نشر الشهادة في السجل الوطني العام وإخطار وزارة التربية والتعليم والبحث العلمي رسمياً.`,
                'channels_published': 'الموقع الرسمي للمجلس، السجل الوطني العام، وكالة الأنباء الرسمية، والقنوات الموثقة',
                'ministry_acknowledgment_notes': `تم الاستلام الرسمي والتوجيه الفوري بإدراج (${prog} — ${inst}) في قوائم التعليم العالي المعتمد وبوابة التنسيق والقبول الموحدة.`,
                'admissions_notes': 'تم تحديث بيانات بوابة التنسيق والقبول الموحدة بوسم الاعتماد الرسمي والطاقة الاستيعابية المعتمدة.',
                'allow_comments': true,
                'is_published': true,
            };
            if (Object.prototype.hasOwnProperty.call(map, name)) return setVal(el, map[name]);
            return false;
        },
    });

    // 6. User Profile, CV & Personal Documents (profile)
    window.CAQASmartAutofill.registerCycleAdapter('profile', {
        fillField: function (el, preset, ctx) {
            const name = (el.name || '').trim();
            const user = ctx.user || {};
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '3026';
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';

            const map = {
                'job_title': user.role_label || 'خبير وأكاديمي في ضمان الجودة',
                'highest_degree': 'دكتوراه (PhD)',
                'academic_title': user.academic_title || 'أستاذ مشارك',
                'city': 'صنعاء',
                'governorate': 'أمانة العاصمة — صنعاء',
                'bio': `أكاديمي ومتخصص في ضمان جودة التعليم العالي والاعتماد الأكاديمي (${user.role_label || ''})، مشارك في تطوير المعايير الوطنية ومراجعة البرامج الجامعية.`,
                'academic_profile_url': 'https://scholar.google.com/citations?user=caqa_yemen',
                'evaluator_certificate_number': `CAQA-REV-CERT-${year}-${ref}`,
                'issuing_authority': 'مجلس الاعتماد الأكاديمي وضمان جودة التعليم — الجمهورية اليمنية',
                'issue_date': today,
            };
            if (Object.prototype.hasOwnProperty.call(map, name)) return setVal(el, map[name]);
            return false;
        },
    });
})();
