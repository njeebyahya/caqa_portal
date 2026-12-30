/**
 * CAQA Smart Auto-Fill Assistant — Phase 3 Adapter
 * التخصيص العميق لدورة الاعتماد الأكاديمي الستة (ماسي / ذهبي / فضي / برونزي / متوسط ومختلط / رفض)
 * والدعم الفني الاختياري وجلسات مجلس الإدارة.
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

    function tierLabelAr(preset) {
        const map = {
            diamond: 'الاعتماد الماسي الكامل (≥ 85% — 7 سنوات)',
            gold: 'الاعتماد الذهبي الكامل (70%–84.99% — 7 سنوات)',
            silver: 'الاعتماد الفضي المشروط (55%–69.99% — 4 سنوات)',
            bronze: 'الاعتماد البرونزي المشروط (40%–54.99% — سنتان)',
            mixed: 'التقييم المتوسط والمختلط (معايير مستوفاة وأخرى تحتاج تحسيناً)',
            reject: 'عدم الاستيفاء / الرفض (< 40% — حظر سنة وفتح التظلم)',
        };
        return map[preset.id] || 'الاعتماد الأكاديمي';
    }

    window.CAQASmartAutofill.registerCycleAdapter('accreditation', {
        fillField: function (el, preset, ctx, idx) {
            const name = (el.name || '').trim();
            const lower = name.toLowerCase();
            const pid = preset.id || 'gold';
            const tone = preset.tone || 'gold';
            const tier = preset.tier || 'GOLD';
            const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
            const col = (ctx.entity && ctx.entity.college_name) || 'كلية الحاسوب وتكنولوجيا المعلومات';
            const prog = (ctx.entity && ctx.entity.program_name) || 'بكالوريوس الذكاء الاصطناعي';
            const gov = (ctx.entity && ctx.entity.institution_governorate) || 'أمانة العاصمة — صنعاء';
            const pres = (ctx.people && ctx.people.president) || 'أ.د. رئيس الجامعة';
            const qo = (ctx.people && ctx.people.quality_officer) || 'أ.د. مسؤول الجودة';
            const faculty = (ctx.people && ctx.people.faculty_samples) || ['أ.د. عبدالله المعمري', 'د. خالد الشامي', 'د. نادية الأصبحي'];
            const year = (ctx.dates && ctx.dates.year) || '2026';
            const acYear = (ctx.dates && ctx.dates.academic_year) || '2026/2027';
            const ref = (ctx.dates && ctx.dates.ref_suffix) || '2026';
            const today = (ctx.dates && ctx.dates.today) || '2026-12-26';
            const plus3 = (ctx.dates && ctx.dates.plus_3) || today;
            const plus5 = (ctx.dates && ctx.dates.plus_5) || today;
            const tierAr = tierLabelAr(preset);

            // --- A. Application Create & Phase 1 ---
            if (name === 'is_renewal' || name === 'is_second_verification_visit') {
                return setVal(el, false);
            }
            if (name === 'has_valid_final_license_confirmed' || name === 'graduated_first_cohort_confirmed' || name === 'hard_copies_5_delivered_confirmed' || name === 'electronic_copy_delivered_confirmed') {
                return setVal(el, true);
            }
            if (name === 'ministerial_eligibility_decree_ref') return setVal(el, `قرار وزير التعليم العالي رقم (${ref}) لسنة ${year}م`);
            if (name === 'first_cohort_graduation_year') return setVal(el, parseInt(year, 10) - 1);
            if (name === 'contact_person_name') return setVal(el, qo);
            if (name === 'contact_email') return setVal(el, (ctx.user && ctx.user.email) || 'quality@caqa.edu.ye');
            if (name === 'contact_phone') return setVal(el, (ctx.user && ctx.user.phone) || '777123456');
            if (name === 'confirm_dean_signature' || name === 'confirm_president_signature' || name === 'confirm_agreement_signature' || name === 'confirm_chairman_final_signature' || name === 'confirm_coi_clean' || name === 'confirm_coi_policy' || name === 'obligations_8_acknowledged' || name === 'refresher_training_completed' || name === 'logistics_support_confirmed') {
                return setVal(el, true);
            }
            if (name === 'formation_notes') return setVal(el, 'تشكيل فريق المراجعة المكتبية الأولية لفحص التقييم الذاتي والشواهد وتسليم التقرير الأولي خلال 30 يوماً (دليل 2022م ص58).');
            if (name === 'chairman_review_notes') return setVal(el, 'تم استلام واعتماد التقرير الأولي للضم في الملف الجامع (خ) وتوجيه مدير عام الاعتماد برفع مقترح فريق المراجعة الخارجية (المرحلة ث).');
            if (name === 'request_subject') return setVal(el, 'طلب استكمال محاضر مجالس الأقسام وملفات التقييم المباشر');
            if (name === 'request_body') return setVal(el, 'يرجى موافاة فريق المراجعة الأولية عبر منسّق المجلس بمحاضر مراجعة مخرجات التعلم وخطط التحسين الموقّعة خلال 5 أيام.');
            if (name === 'objection_ruling_notes') return setVal(el, 'تم النظر في مبررات المؤسسة وإصدار قرار المجلس وفق ضوابط دليل 2022م (ص59).');
            if (name === 'university_appointed_coordinator') return setVal(el, qo);
            if (name === 'university_coordinator_phone') return setVal(el, '777445566');
            if (name === 'educational_resources_evaluation') return setVal(el, `تمت معاينة المكتبة المركزية والمصادر الإلكترونية ونماذج الاختبارات ومشاريع التخرج لـ (${prog}) وتبين توافقها مع المعايير الوطنية ومخرجات التعلم.`);
            if (name === 'extension_request_reason') return setVal(el, 'استكمال معاينة مواقع التدريب السريري والمختبرات التخصصية وإجراء المقابلات الإضافية.');
            if (name === 'unscheduled_scope_notes') return setVal(el, 'زيارة مفاجئة غير مجدولة للتحقق الميداني الفوري من انتظام العملية التعليمية والمختبرات وفق دليل 2022م (ص61).');
            if (name === 'chapter_1_intro') return setVal(el, `الفصل الأول (المقدمة): استعراض البيانات التعريفية لـ (${prog} — ${inst})، تشكيل فريق المراجعة الخارجية المعتمد، ومنهجية التقييم المكتبي والزيارة الميدانية.`);
            if (name === 'chapter_2_standards_compliance') return setVal(el, `الفصل الثاني (استيفاء المعايير): تحليل مفصل لمدى استيفاء كافة المعايير والمؤشرات الوطنية والشواهد المرجعية المرقّمة لـ (${prog}) بمستوى (${tierAr}).`);
            if (name === 'chapter_3_strengths_and_proposals') return setVal(el, `الفصل الثالث (نقاط القوة ومقترحات التحسين): توثيق أبرز مكامن القوة الميدانية والمصادر التعليمية وتوصيات التحسين المستمر المزمنة.`);
            if (name === 'chapter_4_accreditation_recommendations') return setVal(el, `الفصل الرابع (توصيات الاعتماد): يوصي فريق المراجعة الخارجية بمنح الاعتماد الأكاديمي المستحق لـ (${prog} — ${inst}) ضمن مستوى (${tierAr}) وفق سلم دليل 2022م.`);
            if (name === 'council_recommendations_memo') return setVal(el, `مخاطبة رسمية من مجلس الاعتماد الأكاديمي إلى قيادة ${inst} بتوصيات التقرير النهائي للمراجعة الخارجية للرد الرسمي عليها قبل إعداد المحضر المشترك.`);
            if (name === 'uni_recommendations_reply_text') return setVal(el, `تُثمّن ${inst} توصيات التقرير النهائي وتؤكد التزامها الكامل باستيعاب كافة التوصيات التطويرية ضمن خطة التحسين المستمر المعتمدة.`);
            if (name === 'president_decree_ref') return setVal(el, `مذكرة رئيس الجامعة رقم (${ref}/${year})`);
            if (name === 'duration_months') return setVal(el, 9);
            if (name === 'extension_months') return setVal(el, 3);
            if (name === 'extension_reason') return setVal(el, 'استكمال توثيق الشواهد المخبرية ومراجعة مخرجات التعلم بالتنسيق مع فريق الدعم الفني.');
            if (name === 'uni_action') return pickOption(el, ['SIGN', 'REVIEWED']);
            if (name === 'payment_reference') return setVal(el, `CBY-${year}-${ref}`);

            // --- B. Phase 2: SSR, Preliminary Tables, Indicators & Technical Support ---
            const phase2Map = {
                'executive_summary': `تقرير التقييم الذاتي الشامل لـ (${prog} — ${inst}) للعام (${acYear})، مُعدّ وفق أدلة مجلس الاعتماد الأكاديمي اليمني ومتكامل مع مخرجات نظام ضمان الجودة الداخلي (قرار 16/2020) ضمن مستوى مستهدف: ${tierAr}.`,
                'historical_background': `تأسست ${inst} كمؤسسة تعليم عالٍ وطنية رائدة وتضم (${col}) ومجموعة من البرامج الأكاديمية المعتمدة، وقد استكملت بناء منظومة ضمان الجودة الداخلية وفق قرار 16/2020م.`,
                'methodology': 'تشكيل لجان المعايير التخصصية، جمع وتصنيف الشواهد المرقّمة، تحليل الفجوات، ومراجعة المخرجات مع أصحاب المصلحة.',
                'internal_committee_names': `${qo} (رئيساً)، ${faculty.join('، ')}`,
                'supervisory_committee_names': `${pres} (رئيساً)، نائب رئيس الجامعة للشؤون الأكاديمية، ${qo} (مقرراً)`,
                'executive_committee_names': `${qo} (رئيس اللجنة التنفيذية)، وممثلو المعايير: ${faculty.join('، ')}`,
                'evidence_collection_schedule': `خطة زمنية لمدة (6 أشهر) للعام ${acYear}: الشهر 1–2 تشكيل فرق المعايير وجمع الوثائق، الشهر 3–4 تحليل الفجوات ومطابقة الشواهد، الشهر 5–6 المراجعة النهائية ومناقشة النتائج وإعداد الـ 5 نسخ الورقية والإلكترونية.`,
                'initial_results_discussion_summary': `تمت مناقشة النتائج الأولية لدراسة التقييم الذاتي في ورش عمل موسعة بمشاركة قيادة ${inst} وأعضاء هيئة التدريس وممثلي الطلبة والخريجين، وتم استيعاب كافة الملاحظات وتضمينها في خطة التحسين.`,
                'president_data_accuracy_letter': `خطاب رئيس ${inst} الموجه لرئيس مجلس الاعتماد رقم (${ref}/${year}) المؤكد لصحة ودقة جميع بيانات وتقارير وشواهد الدراسة الذاتية.`,
                'chairman_notes': `تُعتمد توصية لجنة التحقق من الجاهزية بالسير في استكمال إجراءات الاعتماد والانتقال إلى المرحلة (ت) لتشكيل فريق المراجعة المكتبية الأولية.`,
                'strengths_overview': `توافر كوادر أكاديمية مؤهلة، وتكامل مخرجات نظام ضمان الجودة الداخلي (PILOs وخطة التحسين الـ 7 أعمدة)، واستقرار البنية التحتية والمختبرات ضمن مستوى (${tierAr}).`,
                'weaknesses_and_challenges': 'توسيع النشر العلمي المشترك وتطوير الشراكات الميدانية مع قطاع سوق العمل ضمن خطة التحسين المزمنة.',
                'strategic_vision': `الريادة الوطنية والإقليمية في التعليم والبحث التطبيقي لـ (${prog}) بما يخدم التنمية المستدامة.`,
                'strategic_mission': `إعداد كفاءات مؤهلة علمياً ومهنياً في (${prog}) عبر بيئة تعليمية معتمدة وبحث علمي مبتكر وشراكة مجتمعية فاعلة.`,
                'strategic_values': 'الجودة، النزاهة الأكاديمية، الشفافية، الابتكار، والمسؤولية المجتمعية.',
                'strategic_goals': 'تحديث المناهج وفق NARS، رفع كفاءة الكادر التدريسي، تعزيز البنية المخبرية، وتوسيع الشراكات مع سوق العمل.',
                'owner_name': `رئاسة ومجلس أمناء ${inst}`,
                'owner_nationality': 'يمني',
                'establishment_year': 1970,
                'founding_decree_ref': 'قرار الإنشاء والترخيص النهائي الساري',
                'initial_license_ref': `MOHE-FINAL-${year}-${ref}`,
                'colleges_count': 6,
                'departments_count': 28,
                'described_programs_count': 56,
                'undescribed_programs_count': 0,
                'affiliated_centers': 'مركز التطوير الأكاديمي وضمان الجودة، مركز الحاسوب، مركز البحوث والدراسات',
                'branches': 'المقر الرئيسي — أمانة العاصمة',
                'address': `${gov} — الحرم الجامعي الرئيسي`,
                'board_of_trustees': `مجلس أمناء ومجلس جامعة ${inst}`,
                'website': 'https://su.edu.ye',
                'email': 'info@su.edu.ye',
                'phone': '01-464310',
                'president_full_name': pres,
                'president_rank': 'أستاذ دكتور',
                'president_qualification': 'دكتوراه (PhD)',
                'president_specialization': 'إدارة التعليم العالي والتخصص الأكاديمي',
                'president_appointment_date': '2022-01-15',
                'president_mobile': '777100200',
                'president_email': 'president@su.edu.ye',
                'prog_degree_granted': prog,
                'prog_credit_hours': 132,
                'prog_launch_year': 2021,
                'prog_serving_departments': 'قسم علوم الحاسوب، قسم الرياضيات والعلوم الأساسية',
                'prog_college_council': `مجلس ${col}`,
                'prog_other_councils': `مجلس جامعة ${inst} والمجلس الأكاديمي`,
                'team_full_name': faculty[idx % faculty.length] || qo,
                'team_qualification': 'دكتوراه',
                'team_specialization': 'ضمان الجودة والتخصص الأكاديمي',
                'team_role': idx === 0 ? 'رئيس الفريق' : 'عضو لجنة معيار',
                'team_assigned_standards': 'المعايير 1–9',
                'team_follow_up': qo,
                'team_phone': '777112233',
                'team_email': 'qa@su.edu.ye',
                'fac_full_name': faculty[idx % faculty.length] || 'د. عضو هيئة تدريس',
                'fac_department': 'قسم التخصص الأكاديمي',
                'fac_qualification': 'دكتوراه',
                'fac_specialization': 'علوم الحاسوب والذكاء الاصطناعي',
                'fac_academic_rank': 'أستاذ مشارك',
                'fac_weekly_load': 12,
                'office_category': 'مكاتب قيادة وهيئة تدريس',
                'office_location': `${col} — الدور الثاني`,
                'office_area_sqm': 28,
                'office_occupants': 2,
                'office_notes': 'مجهز ومستوفٍ لمتطلبات المعيار 6.1',
                'member_full_name': faculty[idx % faculty.length] || qo,
                'member_qualification': 'دكتوراه',
                'member_role': 'عضو لجنة إعداد الدراسة الذاتية',
                'member_assigned_standards': 'المعايير 1–4',
                'evidence_title': `شاهد موثّق ومعتمد — ${prog} (${ref})`,
                'evidence_url': 'https://su.edu.ye/qa/evidences',
                'has_program_labs': '1',

                // Technical Support
                'request_letter_text': `تتقدم ${inst} (${col}) بطلب مسار الدعم الفني للتأهيل للاعتماد الأكاديمي لـ (${prog}) للاستفادة من النزولات الميدانية والورش التدريبية والاستشارات الفنية قبل التسليم النهائي.`,
                'activity_date': today,
                'completion_report': `أتمّ فريق الدعم الفني كافة الأنشطة التأهيلية (النزول الميداني، الورشة التدريبية، والجلسة الاستشارية) وأصبحت ملفات التقييم الذاتي والشواهد لـ (${prog}) جاهزة للتسليم الرسمي.`,
            };
            if (Object.prototype.hasOwnProperty.call(phase2Map, name)) {
                return setVal(el, phase2Map[name]);
            }

            // Unified Phase 2 Master Form per-indicator & per-required-evidence fields
            if (name === 'institutional_likert_rating' || lower.startsWith('ind_likert_')) {
                const likertById = { diamond: 5, gold: 4, silver: 3, bronze: 2, mixed: (idx % 3 === 0 ? 5 : (idx % 3 === 1 ? 3 : 2)), reject: 1 };
                return setVal(el, likertById[pid] || 4);
            }
            if (name === 'compliance_level' || lower.startsWith('ind_compliance_')) {
                if (pid === 'diamond' || pid === 'gold') return pickOption(el, ['MET', 'FULLY_MET', 'SUBSTANTIALLY_MET']);
                if (pid === 'reject') return pickOption(el, ['NOT_MET', 'PARTIALLY_MET']);
                return pickOption(el, ['PARTIALLY_MET', 'SUBSTANTIALLY_MET']);
            }
            if (lower.startsWith('ind_justification_')) {
                return setVal(el, `تم التحقق داخلياً من واقع استيفاء هذا المؤشر في (${inst}) وفق الشواهد الموثقة ضمن مستوى (${tierAr}).`);
            }
            if (lower.startsWith('ind_strengths_')) {
                return setVal(el, 'توثيق رسمي منتظم ووجود آليات متابعة دورية ومعتمدة في المجالس الأكاديمية.');
            }
            if (lower.startsWith('ind_gaps_')) {
                return setVal(el, pid === 'diamond' ? 'فرصة تطويرية محدودة للتحديث السنوي المستمر.' : 'حاجة لتعزيز التحديث الدوري وزيادة التوثيق الرقمي.');
            }
            if (lower.startsWith('ind_corrective_')) {
                return setVal(el, 'تضمين بند متابعة ربع سنوي ضمن خطة التحسين المستمر (الأعمدة السبعة).');
            }
            if (lower.startsWith('ind_ev_title_')) {
                return setVal(el, `وثيقة شاهد داعم للمؤشر — ${inst} (${year})`);
            }
            if (lower.startsWith('ind_ev_url_')) {
                return setVal(el, '');
            }
            if (name === 'availability' || lower.startsWith('req_avail_')) {
                if (pid === 'reject') return pickOption(el, ['NOT_AVAILABLE', 'PARTIALLY_AVAILABLE']);
                if (pid === 'mixed' && idx % 3 === 2) return pickOption(el, ['NOT_AVAILABLE', 'PARTIALLY_AVAILABLE']);
                return pickOption(el, ['AVAILABLE']);
            }
            if (lower.startsWith('req_ref_')) {
                return setVal(el, `مرفق موثق (${idx + 1})`);
            }
            if (lower.startsWith('req_notes_')) {
                return setVal(el, pid === 'reject' ? 'قيد الاستكمال في غرفة الأدلة' : 'متوفر ومفهرس في غرفة الأدلة الرسمية');
            }

            // --- C. Phase 3: Readiness 2024 (Comprehensive Per-Indicator & Per-Evidence), External Panel Proposal & Board Votes ---
            if (name === 'docs_complete' || name === 'attachments_verified' || name === 'standards_formally_linked' || name === 'chair_public_leadership' || name === 'basic_president_cv_attached' || name === 'basic_dean_cv_attached') {
                return setVal(el, pid !== 'reject');
            }
            if (name === 'recommend_technical_support') {
                return setVal(el, pid === 'reject' || pid === 'bronze');
            }
            if (name === 'basic_agreement_date') return setVal(el, today);
            if (name === 'basic_departments_count') return setVal(el, 5);
            if (name === 'basic_programs_count') return setVal(el, 10);
            if (name === 'basic_address') return setVal(el, `${gov} — الحرم الجامعي الرئيسي`);
            if (name === 'ssr_progress_stage') return setVal(el, pid === 'reject' ? 3 : 4);
            if (lower.startsWith('found_note_') || lower.startsWith('legal_note_') || lower.startsWith('ssr18_note_') || lower.startsWith('chk_ind_note_') || lower.startsWith('chk_ev_note_')) {
                return setVal(el, pid === 'reject' ? 'ناقص ويحتاج استكمالاً وتوثيقاً قبل المراجعة الخارجية' : 'تم الفحص والتحقق من التوفر والمطابقة وفق نموذج 2024م');
            }
            if (lower.startsWith('chk_ind_status_') || lower.startsWith('chk_ev_status_')) {
                if (pid === 'reject') return pickOption(el, ['NOT_AVAILABLE', 'PARTIALLY_AVAILABLE']);
                if (pid === 'bronze' || (pid === 'mixed' && idx % 3 === 2)) return pickOption(el, ['PARTIALLY_AVAILABLE']);
                return pickOption(el, ['AVAILABLE']);
            }
            if (lower.startsWith('found_') || lower.startsWith('legal_') || lower.startsWith('ssr18_')) {
                if (el.tagName.toLowerCase() === 'select') {
                    if (pid === 'reject') return pickOption(el, ['NOT_AVAILABLE', 'PARTIALLY_AVAILABLE']);
                    if (pid === 'mixed' && idx % 4 === 3) return pickOption(el, ['PARTIALLY_AVAILABLE']);
                    return pickOption(el, ['AVAILABLE']);
                }
                if (el.type === 'checkbox') return setVal(el, pid !== 'reject');
                return setVal(el, pid === 'reject' ? 'غير مكتمل — مطلوب استيفاء' : 'مستوفٍ وموثّق بالكامل');
            }
            if (name === 'report_summary') {
                return setVal(el, pid === 'reject'
                    ? `أظهر الفحص المكتبي والميداني الأولي لـ (${inst}) وجود نواقص جوهرية في الشواهد المرجعية وتوثيق المعايير تستوجب التأجيل واستكمال المتطلبات قبل تشكيل فريق التقييم الخارجي.`
                    : `أثبت الفحص الأولي للجاهزية (وفق استمارة أكتوبر 2024م) استيفاء (${inst}) لمتطلبات الوضع القانوني والمرفقات التأسيسية (أ–و) وبنود الجاهزية الـ 18 وتوفر الشواهد المرجعية بنسبة عالية تؤهلها لتشكيل فريق التقييم الخارجي.`);
            }
            if (name === 'deficiency_notes') {
                return setVal(el, pid === 'reject'
                    ? 'استكمال المرفقات المرجعية الناقصة وتحديث ملفات غرفة الأدلة وتوفير الوثائق القانونية السارية.'
                    : 'لا توجد نواقص جوهرية تعيق السير؛ يُراعى تحديث فهرس المرفقات الرقمية قبل الزيارة الميدانية.');
            }
            if (name === 'committee_chair_name') return setVal(el, 'أ.د. رئيس لجنة التحقق الميداني من الجاهزية');
            if (name === 'committee_member_1_name') return setVal(el, faculty[0] || 'د. عضو لجنة التحقق الأول');
            if (name === 'committee_member_2_name') return setVal(el, faculty[1] || 'د. عضو لجنة التحقق الثاني');
            if (name === 'readiness_visit_date') return setVal(el, today);
            if (name === 'completion_deadline_days') return setVal(el, 30);
            if (name === 'chair_experience_years') return setVal(el, 12);
            if (name === 'members_min_experience_years') return setVal(el, 8);
            if (name === 'proposal_rationale') return setVal(el, `تم ترشيح أعضاء فريق التقييم الخارجي لـ (${prog}) من ذوي الخبرة التخصصية العالية مع التحقق التام من عدم مشاركتهم في الدعم الفني أو وجود أي تضارب مصالح.`);
            if (name === 'result') {
                return pickOption(el, pid === 'reject' ? ['DEFER_6M_REVERIFY', 'DEFICIENCY_RETURNED'] : ['READY']);
            }
            if (name === 'member_user_ids' && el.multiple) {
                const chairSel = el.form ? el.form.querySelector('select[name="chair_user_id"]') : null;
                const chairVal = chairSel ? chairSel.value : '';
                const opts = Array.from(el.options).filter(o => !o.disabled && o.value !== '' && o.value !== chairVal);
                Array.from(el.options).forEach(o => { o.selected = false; });
                opts.slice(0, Math.min(3, opts.length)).forEach(o => { o.selected = true; });
                dispatch(el);
                return true;
            }
            if (lower.startsWith('vote_') && name !== 'vote_choice') {
                return pickOption(el, ['APPROVE']);
            }

            // --- D. Phases 4 & 5: Precision Tier-Matched Indicator Scoring & Site Visit (Unified Save-All + Legacy) ---
            if (name === 'awarded_score' || lower.startsWith('ind_score_')) {
                const maxV = parseFloat(String(el.max || '10').replace(',', '.')) || 10;
                let r = preset.ratio || 0.785;
                if (pid === 'mixed') {
                    const wave = [0.86, 0.72, 0.56, 0.78, 0.48, 0.82];
                    r = wave[idx % wave.length];
                }
                const val = Number(Math.min(maxV, Math.max(0, maxV * r)).toFixed(2));
                return setVal(el, val);
            }
            if (lower.startsWith('ind_attach_')) {
                return setVal(el, `EV-${year}-${String((idx % 99) + 1).padStart(2, '0')}`);
            }
            if (lower.startsWith('ind_notes_')) {
                return setVal(el, pid === 'reject'
                    ? 'لم تتطابق الوثائق المرفقة مع متطلبات المؤشر وتوجد فجوات جوهرية تستلزم المعالجة.'
                    : `تم فحص الشواهد ومطابقتها مع التقييم الذاتي لـ (${prog}) وتوثيق الاستيفاء ضمن مستوى (${tierAr}).`);
            }
            if (lower.startsWith('ind_src_') || ['source_document_review', 'source_observation', 'source_individual_interview', 'source_group_interview',
                 'ch1_intro_verified', 'ch2_compliance_verified', 'ch3_strengths_recs_verified', 'ch4_accreditation_rec_verified',
                 'report_delivery_within_2weeks'].includes(name)) {
                return setVal(el, true);
            }
            if (name === 'reviewer_match' || lower.startsWith('ev_match_')) {
                if (pid === 'reject') return pickOption(el, ['NOT_MATCHED']);
                if (pid === 'mixed' && idx % 3 === 2) return pickOption(el, ['NOT_MATCHED']);
                return pickOption(el, ['MATCHED']);
            }
            if (name === 'reviewer_notes' || lower.startsWith('ev_notes_')) {
                return setVal(el, pid === 'reject'
                    ? 'الشاهد غير مطابق أو ناقص التوثيق الرسمي.'
                    : 'تمت مراجعة الشاهد ومطابقته رسمياً ✓');
            }
            if (name === 'verbal_judgment' || lower.startsWith('cat_judgment_')) {
                if (pid === 'diamond' || pid === 'gold') return pickOption(el, ['MET']);
                if (pid === 'reject') return pickOption(el, ['NOT_MET']);
                return pickOption(el, ['PARTIALLY_MET']);
            }
            if (lower.startsWith('cat_strengths_')) {
                return setVal(el, pid === 'reject'
                    ? 'توفر الهيكل التنظيمي الأساسي مع الحاجة لتطوير التطبيق الفعلي.'
                    : `توافر شواهد موثّقة وممارسات جودة مؤسسية متقدمة في (${inst}) بمستوى (${tierAr}).`);
            }
            if (lower.startsWith('cat_weaknesses_')) {
                return setVal(el, pid === 'reject'
                    ? 'قصور جوهري في استيفاء المؤشرات وتوثيق الأدلة المرجعية.'
                    : 'توسيع الأرشفة الإلكترونية وتحديث خطط القياس الدوري لمخرجات التعلم.');
            }
            if (lower.startsWith('cat_improve_')) {
                return setVal(el, `تفعيل خطة التحسين المستمر الدورية وربط مؤشرات الأداء بمخرجات (${prog}).`);
            }
            if (name === 'revision_days') return setVal(el, 5);
            if (name === 'reply_days') return setVal(el, 7);
            if (name === 'amount_yer') return setVal(el, 150000);
            if (name === 'voucher_number') return setVal(el, `VCH-DISB-${year}-${ref}`);
            if (name === 'start_date') return setVal(el, plus3);
            if (name === 'end_date') return setVal(el, plus5);
            if (name === 'visit_location') return setVal(el, `${inst} — ${col} (${gov})`);
            if (name === 'logistics_coordinator') return setVal(el, qo);
            if (name === 'facility_name' || name === 'facility_name[]') return setVal(el, `معمل التخصص والتطبيق العملي والذكاء الاصطناعي — ${col}`);
            if (name === 'capacity_students' || name === 'capacity_students[]') return setVal(el, 35);
            if (name === 'adequacy_rating' || name === 'adequacy_rating[]') {
                return pickOption(el, pid === 'reject' ? ['INADEQUATE', 'POOR'] : ['EXCELLENT', 'ADEQUATE']);
            }
            if (name === 'detailed_observations' || name === 'detailed_observations[]') {
                return setVal(el, pid === 'reject'
                    ? 'توجد نواقص في التجهيزات المخبرية واشتراطات السلامة المهنية تتطلب استكمالاً فورياً.'
                    : `تمت معاينة المرفق ميدانياً وتبين توافر التجهيزات الحديثة ومعايير السلامة والطاقة الاستيعابية الملائمة لطلبة (${prog}).`);
            }
            if (name === 'attendees_count' || name === 'attendees_count[]') return setVal(el, 22);
            if (name === 'key_findings' || name === 'key_findings[]') {
                return setVal(el, pid === 'reject'
                    ? 'أفاد المشاركون بوجود فجوات في التطبيق العملي والإرشاد الأكاديمي تستلزم معالجة عاجلة.'
                    : `أكد المشاركون في المقابلة الميدانية رضاهم العالي عن جودة التدريس والتطبيق العملي ومواءمة مخرجات (${prog}) لاحتياجات سوق العمل.`);
            }
            if (name === 'agenda_details') {
                return setVal(el, 'اليوم الأول: اللقاء التحضيري وفحص الوثائق الأصلية.\nاليوم الثاني: معاينة المعامل والقاعات والمكتبة ومقابلة الطلبة والخريجين وهيئة التدريس.\nاليوم الثالث: المداولة واللقاء الختامي.');
            }
            if (name === 'final_exit_meeting_notes') {
                return setVal(el, `انعقد اللقاء الختامي بحضور قيادة ${inst} وعمادة ${col} وعُرضت أبرز نقاط القوة والملاحظات التطويرية ضمن مستوى (${tierAr}).`);
            }
            if (name === 'institution_reply_text') {
                return setVal(el, `تؤكد رئاسة ${inst} تقديرها لجهود فريق التقييم الخارجي، وتقرّ بالوقائع الميدانية الواردة بالمسودة مع إرفاق الوثائق التكميلية المحدّثة ضمن خطة التحسين المستمر.`);
            }
            if (name === 'team_response_to_reply') {
                return setVal(el, 'اطّلع فريق التقييم الخارجي على رد الجامعة ومرفقاتها الرسمية وثبّت ما يتوافق مع الوقائع الميدانية في التقرير النهائي.');
            }
            if (name === 'final_recommendation') {
                if (pid === 'diamond' || pid === 'gold') return pickOption(el, ['FULL_ACCREDITATION']);
                if (pid === 'reject') return pickOption(el, ['POSTPONE_OR_DENY']);
                return pickOption(el, ['CONDITIONAL_ACCREDITATION']);
            }
            if (name === 'technical_review_findings') {
                return setVal(el, `استوفى التقرير النهائي للفصول الأربعة الرسمية والالتزام بمهلة الأسبوعين بدقة منهجية، وتتطابق الدرجات مع توصية (${tierAr}).`);
            }
            if (name === 'joint_discussion_minutes') {
                return setVal(el, `انعقدت الجلسة المشتركة بين لجنة المراجعة الفنية وفريق التقييم الخارجي وأُقرّ رفع التقرير النهائي ضمن الملف الجامع لمجلس الإدارة بتوصية (${tierAr}).`);
            }

            // --- E. Phase 6: Comprehensive Dossier, Tiered Board Voting & Decision ---
            if (name === 'comprehensive_dossier_notes') {
                return setVal(el, `اكتملت المكونات الستة للملف الجامع لـ (${prog} — ${inst}) ورُفع إلى رئيس المجلس لإدراجه في جلسة القرار النهائي.`);
            }
            if (name === 'vote_choice') {
                return pickOption(el, [tier === 'DENIED' ? 'REJECT' : tier, tier]);
            }
            if (name === 'legal_justifications') {
                return setVal(el, `استناداً إلى قرار إنشاء مجلس الاعتماد الأكاديمي ولائحته التنفيذية ونتائج الملف الجامع والتقييم الموزون وتصويت جلسة المجلس، تقرر: ${tierAr}.`);
            }
            if (name === 'corrective_requirements') {
                return setVal(el, 'الالتزام بتقديم التقارير السنوية لضمان الجودة ومتابعة تنفيذ خطة التحسين المستمر ذات الأعمدة السبعة.');
            }
            if (name === 'deficit_severity') {
                return pickOption(el, pid === 'reject' ? ['SEVERE'] : ['MODERATE']);
            }
            if (name === 'unmet_standards_summary') {
                return setVal(el, pid === 'reject' ? 'عجز جوهري في معايير الكادر المتفرغ والمرافق المخبرية وتوثيق مخرجات التعلم.' : 'تم استيفاء المعايير الأساسية مع ملاحظات تطويرية محدودة.');
            }
            if (name === 'required_actions_for_accreditation') {
                return setVal(el, 'استكمال تعيين الكادر المتفرغ وتحديث التجهيزات المخبرية وإعادة التقييم بعد انتهاء المدة القانونية.');
            }

            return false;
        },
    });
})();
