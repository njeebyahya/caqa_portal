/**
 * CAQA Smart Auto-Fill Assistant — Phase 1 Core Engine (Optional, RBAC-Respecting)
 * محرك التعبئة الذكية الاختيارية في جميع استمارات وجداول وتقارير دورات النظام.
 *
 * Principles:
 *  - Strictly optional & non-destructive: NEVER auto-submits any form.
 *  - Respects RBAC: only attaches to editable POST forms already visible to the user.
 *  - Fetches real live system defaults (user, institution, college, program, dates) from
 *    /accounts/api/autofill-context/ instead of placeholder gibberish.
 *  - Generates real small PNG / PDF binary files via DataTransfer for file upload inputs.
 *  - Extensible via window.CAQASmartAutofill.registerCycleAdapter(...) for Phases 2-4.
 */
(function () {
    'use strict';

    if (window.CAQASmartAutofill) return;

    const SKIP_ACTION_PATTERNS = [
        /logout/i, /login/i, /delete/i, /discard/i, /remove/i, /cancel/i,
        /password/i, /toggle/i, /clear-all/i, /mark.*read/i, /assistant\/api/i,
        /sysadmin\/settings/i, /backups/i
    ];

    // =========================================================================
    // 1. Cycle Detection & Quality Presets
    // =========================================================================
    function detectCycle(path, formAction) {
        const hay = `${path || ''} ${formAction || ''}`.toLowerCase();
        if (hay.includes('/institutions/opening/')) return 'opening';
        if (hay.includes('/internal-qa/')) return 'internal_qa';
        if (hay.includes('/accreditation/') || hay.includes('/site-visits/')) return 'accreditation';
        if (hay.includes('/surveillance/')) return 'surveillance';
        if (hay.includes('/grievances/complaints/')) return 'complaints';
        if (hay.includes('/grievances/')) return 'grievances';
        if (hay.includes('/standards/')) return 'standards';
        if (hay.includes('/decisions/')) return 'decisions';
        if (hay.includes('/profile/')) return 'profile';
        return 'general';
    }

    const CYCLE_PRESETS = {
        opening: [
            { id: 'excellent', label: '⭐ تعبئة ممتازة (اجتياز عالي ~90% بلا فيتو كادر)', ratio: 0.90, tone: 'excellent', badge: 'success' },
            { id: 'good', label: '✅ تعبئة جيدة (اجتياز مستوفٍ ~82%)', ratio: 0.82, tone: 'good', badge: 'primary' },
            { id: 'below', label: '⚠️ تعبئة متوسطة / غير مستوفٍ (~65% لاختبار النواقص)', ratio: 0.65, tone: 'weak', badge: 'warning' },
        ],
        accreditation: [
            { id: 'diamond', label: '💎 اعتماد ماسي (≥ 88% — 7 سنوات)', ratio: 0.90, tier: 'DIAMOND', tone: 'excellent', badge: 'info' },
            { id: 'gold', label: '🥇 اعتماد ذهبي (~78% — 7 سنوات)', ratio: 0.785, tier: 'GOLD', tone: 'gold', badge: 'warning' },
            { id: 'silver', label: '🥈 اعتماد فضي مشروط (~62% — 4 سنوات)', ratio: 0.62, tier: 'SILVER', tone: 'good', badge: 'secondary' },
            { id: 'bronze', label: '🥉 اعتماد برونزي مشروط (~48% — سنتان)', ratio: 0.48, tier: 'BRONZE', tone: 'moderate', badge: 'dark' },
            { id: 'mixed', label: '📊 جيد / متوسط ومختلط (تفاوت واقعي بين المعايير)', ratio: 0.68, tier: 'SILVER', tone: 'mixed', badge: 'primary' },
            { id: 'reject', label: '❌ غير مستوفٍ / رفض (< 38% لاختبار الرفض والتظلم)', ratio: 0.34, tier: 'DENIED', tone: 'weak', badge: 'danger' },
        ],
        general: [
            { id: 'excellent', label: '⭐ تعبئة ممتازة (مستوفٍ بالكامل)', ratio: 0.90, tone: 'excellent', badge: 'success' },
            { id: 'good', label: '✅ تعبئة جيدة (متوازنة مع توصيات)', ratio: 0.78, tone: 'good', badge: 'primary' },
            { id: 'mixed', label: '🔀 تعبئة مختلطة / بملاحظات', ratio: 0.62, tone: 'mixed', badge: 'warning' },
        ],
    };

    function getPresetsForCycle(cycle) {
        if (cycle === 'opening') return CYCLE_PRESETS.opening;
        if (cycle === 'accreditation') return CYCLE_PRESETS.accreditation;
        return CYCLE_PRESETS.general;
    }

    // =========================================================================
    // 2. Real Valid Tiny Binary File Generators (PNG & PDF via DataTransfer)
    // =========================================================================
    function createTinyPngBlob() {
        // Valid 1x1 emerald PNG (base64 decoded)
        const b64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
        const bin = atob(b64);
        const bytes = new Uint8Array(bin.length);
        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
        return new Blob([bytes], { type: 'image/png' });
    }

    function createTinyPdfBlob(labelAscii) {
        const txt = (labelAscii || 'CAQA Official Auto-Fill Sample Document 2026').replace(/[()\\]/g, '');
        const stream = `BT /F1 14 Tf 60 720 Td (${txt}) Tj ET`;
        const pdf =
            '%PDF-1.4\n' +
            '1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n' +
            '2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n' +
            '3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n' +
            `4 0 obj << /Length ${stream.length} >> stream\n${stream}\nendstream endobj\n` +
            '5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n' +
            'xref\n0 6\n0000000000 65535 f \n' +
            'trailer << /Size 6 /Root 1 0 R >>\nstartxref\n320\n%%EOF\n';
        return new Blob([pdf], { type: 'application/pdf' });
    }

    function attachSampleFile(inputEl, ctx) {
        if (typeof DataTransfer === 'undefined') return false;
        const nameAttr = `${inputEl.name || ''} ${inputEl.id || ''} ${inputEl.accept || ''}`.toLowerCase();
        const isImage =
            nameAttr.includes('image') || nameAttr.includes('png') || nameAttr.includes('jpg') ||
            nameAttr.includes('avatar') || nameAttr.includes('photo') || nameAttr.includes('logo') ||
            nameAttr.includes('signature') || nameAttr.includes('stamp') || nameAttr.includes('receipt') ||
            nameAttr.includes('proof_of_payment');
        const suffix = (ctx.dates && ctx.dates.ref_suffix) || '2026';
        let file;
        if (isImage) {
            file = new File([createTinyPngBlob()], `caqa_sample_${suffix}.png`, { type: 'image/png' });
        } else {
            file = new File(
                [createTinyPdfBlob(`CAQA Yemen Sample Document ${suffix}`)],
                `caqa_document_${suffix}.pdf`,
                { type: 'application/pdf' }
            );
        }
        try {
            const dt = new DataTransfer();
            dt.items.add(file);
            inputEl.files = dt.files;
            dispatchFieldEvents(inputEl);
            return true;
        } catch (e) {
            return false;
        }
    }

    // =========================================================================
    // 3. Smart Field Value Generator (Core + Extensible Cycle Adapters)
    // =========================================================================
    const cycleAdapters = {};

    function dispatchFieldEvents(el) {
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
    }

    function getToneNarrative(preset, kind, ctx) {
        const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
        const prog = (ctx.entity && ctx.entity.program_name) || 'البرنامج الأكاديمي';
        const year = (ctx.dates && ctx.dates.academic_year) || '2026/2027';
        const tone = preset.tone || 'good';

        const map = {
            excellent: {
                summary: `استيفاء متميز وكامل للمعايير الوطنية المعتمدة في (${prog} — ${inst}) للعام الأكاديمي (${year})، مع توثيق شامل للشواهد والأدلة المرجعية وكفاية واضحة في الكادر التدريسي والبنية التحتية.`,
                strengths: `توافر كادر أكاديمي متخصص ومستقر، وتفعيل متكامل لنظام ضمان الجودة الداخلي ومخرجات التعلم (PILOs)، وتجهيزات مخبرية وتعليمية حديثة مطابقة للمعايير الوطنية.`,
                weaknesses: `توصية تطويرية طفيفة بتوسيع الشراكات البحثية الدولية وزيادة النشر العلمي المشترك لطلبة التخرج.`,
                recommendations: `الاستمرار في تحديث الخطط الدراسية دورياً كل سنتين، وتعزيز مؤشرات الأداء السنوية ورفع التقارير الدورية للمجلس.`,
                notes: `تمت المراجعة والتحقق الكامل من الوثائق والشواهد الرسمية وتطابقها مع الواقع الفعلي بنسبة استيفاء عالية.`,
            },
            gold: {
                summary: `حقق (${prog} — ${inst}) للعام الأكاديمي (${year}) مستوى استيفاء متقدم ضمن الفئة الذهبية (70%–84.99%) عبر المعايير المعتمدة، مع وضوح الحوكمة واستقرار الكادر وتكامل الشواهد الأساسية.`,
                strengths: `وضوح رسالة البرنامج ومواءمة الخطة الدراسية مع المعايير المرجعية الوطنية (NARS)، وتكامل الشواهد المرفقة ومخرجات الجودة الداخلية.`,
                weaknesses: `الحاجة لتعزيز حجم التمويل المخصص للبحث العلمي التطبيقي وتوسيع الشراكات الميدانية مع قطاع سوق العمل.`,
                recommendations: `تنفيذ خطة التحسين المستمر ذات الأعمدة السبعة لرفع مؤشرات البحث العلمي والتدريب العملي خلال دورة الاعتماد.`,
                notes: `تم التحقق المكتبي والميداني وتوثيق مطابقة الشواهد المعتمدة ضمن فئة الاعتماد الذهبي (7 سنوات).`,
            },
            good: {
                summary: `حقق (${prog} — ${inst}) مستوى استيفاء جيداً ومقبولاً وفق المعايير المعتمدة مع وجود عدد من الجوانب القابلة للتطوير والتحسين الممنهج ضمن خطة زمنية محددة.`,
                strengths: `توافر الهيكل الإداري والأكاديمي الأساسي للبرنامج، والتزام واضح بتوثيق المقررات ومتابعة الطلبة.`,
                weaknesses: `بعض النقص الجزئي في استكمال شواهد قياس رضا الخريجين وتحديث جزء من تجهيزات المعامل والمكتبة التخصصية.`,
                recommendations: `إعداد خطة تحسين تصحيحية محددة بمؤشرات قياس ومواعيد إنجاز واضحة لمعالجة الفجوات المرصودة.`,
                notes: `تقييم متوازن يعكس استيفاء المتطلبات الأساسية مع الحاجة لمتابعة خطة التحسين.`,
            },
            moderate: {
                summary: `استيفاء جزئي/مقبول للحد الأدنى في (${prog} — ${inst})، يستدعي تنفيذ خطة تصحيحية مركّزة خلال مدة الاعتماد المشروط لمعالجة أوجه القصور.`,
                strengths: `وجود نواة أكاديمية فاعلة ورغبة مؤسسية حقيقية في استكمال متطلبات ضمان الجودة.`,
                weaknesses: `قصور ملحوظ في عدد أعضاء هيئة التدريس المتفرغين في بعض التخصصات الدقيقة، وضعف توثيق قياس مخرجات التعلم.`,
                recommendations: `استقطاب كادر دكتوراه متفرغ، واستكمال توثيق الشواهد المفقودة، ورفع تقارير متابعة نصف سنوية للمجلس.`,
                notes: `يوصى بمنح اعتماد مشروط قصير الأمد مع متابعة ميدانية لإغلاق الفجوات الحرجة.`,
            },
            mixed: {
                summary: `أظهر التقييم لـ (${prog} — ${inst}) تبايناً واقعياً بين معايير قوية (الرسالة والمناهج) ومعايير تحتاج لتدعيم فوري (الموارد المخبرية والبحث العلمي).`,
                strengths: `قوة توصيف المقررات وانتظام الجداول الدراسية وتعاون القيادات الأكاديمية.`,
                weaknesses: `تفاوت في اكتمال الشواهد التفصيلية ونقص في توثيق أنشطة التحسين المستمر في بعض الأقسام.`,
                recommendations: `توجيه الأولوية لإغلاق الفجوات في المعايير الأقل درجة قبل الزيارة التحققية القادمة.`,
                notes: `تقييم مختلط يعكس نقاط القوة والفرص التطويرية بصورة متوازنة.`,
            },
            weak: {
                summary: `لم يستوفِ (${prog} — ${inst}) الحد الأدنى المطلوب من المعايير الوطنية المعتمدة، لوجود فجوات جوهرية في الكادر المتفرغ والشواهد التوثيقية والبنية التحتية.`,
                strengths: `توافر الرغبة الأولية للبدء بإجراءات التطوير الأكاديمي.`,
                weaknesses: `عجز حرج في الكادر التدريسي المتفرغ، وعدم اكتمال المعامل والتجهيزات الأساسية، وغياب أدلة قياس مخرجات التعلم.`,
                recommendations: `تأجيل/رفض الاعتماد لحين استكمال المتطلبات الحرجة وإعادة التقدم بعد معالجة أوجه القصور الجوهرية.`,
                notes: `رُصدت فجوات جوهرية تحول دون استيفاء شروط الاعتماد في المرحلة الراهنة.`,
            },
        };
        const bucket = map[tone] || map.good;
        return bucket[kind] || bucket.summary;
    }

    function pickSelectOption(selectEl, preset, fieldIndex) {
        const opts = Array.from(selectEl.options).filter(o => !o.disabled && o.value !== '');
        if (!opts.length) return;

        const name = (selectEl.name || selectEl.id || '').toLowerCase();
        const tone = preset.tone || 'good';
        const tier = preset.tier || '';

        const findByValues = (candidates) => {
            for (const c of candidates) {
                const found = opts.find(o => o.value.toUpperCase() === c.toUpperCase());
                if (found) return found;
            }
            return null;
        };

        let chosen = null;

        // Tier voting & accreditation decisions
        if (name.includes('vote_choice') || name.includes('tier')) {
            if (tier) chosen = findByValues([tier, tier === 'DENIED' ? 'REJECT' : tier]);
            if (!chosen) chosen = findByValues(['GOLD', 'DIAMOND', 'SILVER', 'APPROVE']);
        } else if (name.includes('recommendation')) {
            if (tone === 'excellent' || tone === 'gold') {
                chosen = findByValues(['FULL_ACCREDITATION', 'APPROVE', 'GRANT']);
            } else if (tone === 'weak') {
                chosen = findByValues(['POSTPONE_OR_DENY', 'DENIAL_OR_POSTPONEMENT', 'DENIED', 'REJECT']);
            } else {
                chosen = findByValues(['CONDITIONAL_ACCREDITATION', 'CONDITIONAL']);
            }
        } else if (name.includes('vote_') || name.includes('decision') || name.includes('readiness')) {
            if (tone === 'weak') {
                chosen = findByValues(['DEFICIENCY_RETURN', 'RETURN_DEFICIENCY', 'NOT_READY', 'REJECT', 'OBJECT', 'POSTPONE']);
            } else {
                chosen = findByValues(['READY', 'APPROVE', 'APPROVED', 'ACCEPTED', 'ACCEPT_CLEAN']);
            }
        } else if (name.includes('match') || name.includes('availability')) {
            if (tone === 'weak') {
                chosen = findByValues(['NOT_MATCHED', 'NOT_AVAILABLE', 'MISSING', 'PARTIAL']);
            } else if (tone === 'mixed' && fieldIndex % 3 === 2) {
                chosen = findByValues(['PARTIALLY_AVAILABLE', 'PARTIAL', 'NOT_MATCHED']);
            } else {
                chosen = findByValues(['MATCHED', 'AVAILABLE', 'YES']);
            }
        } else if (name.includes('verbal_judgment') || name.includes('score_level') || name.includes('rating') || name.includes('adequacy')) {
            if (tone === 'excellent' || tone === 'gold') {
                chosen = findByValues(['MET', 'FULLY_MET', 'EXCELLENT', 'HIGH', 'ADEQUATE']);
            } else if (tone === 'weak') {
                chosen = findByValues(['NOT_MET', 'INADEQUATE', 'POOR', 'LOW']);
            } else {
                chosen = findByValues(['PARTIALLY_MET', 'SUBSTANTIALLY_MET', 'ADEQUATE', 'MODERATE']);
            }
        }

        if (!chosen) {
            if (selectEl.multiple) {
                // Select up to 3 valid options for multi-selects (e.g. committee members)
                opts.slice(0, Math.min(3, opts.length)).forEach(o => { o.selected = true; });
                dispatchFieldEvents(selectEl);
                return;
            }
            chosen = opts[0];
        }
        selectEl.value = chosen.value;
        dispatchFieldEvents(selectEl);
    }

    function fillSingleField(el, preset, ctx, fieldIndex, cycle) {
        if (!el || el.disabled || el.readOnly) return false;
        const tag = el.tagName.toLowerCase();
        const type = (el.type || '').toLowerCase();
        const name = (el.name || el.id || '').toLowerCase();

        if (type === 'hidden' || type === 'submit' || type === 'button' || type === 'reset' || type === 'password') {
            return false;
        }

        // Allow cycle-specific adapters (Phases 2-4) to override field value cleanly
        const adapter = cycleAdapters[cycle];
        if (adapter && typeof adapter.fillField === 'function') {
            const handled = adapter.fillField(el, preset, ctx, fieldIndex);
            if (handled === true) return true;
        }

        if (type === 'file') {
            return attachSampleFile(el, ctx);
        }

        if (tag === 'select') {
            pickSelectOption(el, preset, fieldIndex);
            return true;
        }

        if (type === 'checkbox') {
            // Confirmations, COI, 4 verification tools, chapter checks, safety compliance
            const isConflictBox = name.includes('conflict') && !name.includes('coi_clean') && !name.includes('coi_policy');
            el.checked = !isConflictBox;
            dispatchFieldEvents(el);
            return true;
        }

        if (type === 'radio') {
            const form = el.form || document;
            const group = Array.from(form.querySelectorAll(`input[type="radio"][name="${CSS.escape(el.name)}"]`));
            if (group.length && !group.some(r => r.checked)) {
                group[0].checked = true;
                dispatchFieldEvents(group[0]);
                return true;
            }
            return false;
        }

        if (type === 'date') {
            if (name.includes('end') || name.includes('deadline') || name.includes('expiry')) {
                el.value = (ctx.dates && ctx.dates.plus_7) || '2026-12-31';
            } else if (name.includes('start') || name.includes('visit')) {
                el.value = (ctx.dates && ctx.dates.plus_3) || '2026-12-29';
            } else {
                el.value = (ctx.dates && ctx.dates.today) || '2026-12-26';
            }
            dispatchFieldEvents(el);
            return true;
        }

        if (type === 'datetime-local') {
            const d = (ctx.dates && ctx.dates.plus_3) || '2026-12-29';
            el.value = `${d}T10:00`;
            dispatchFieldEvents(el);
            return true;
        }

        if (type === 'email') {
            el.value = (ctx.user && ctx.user.email) || 'quality@caqa.edu.ye';
            dispatchFieldEvents(el);
            return true;
        }

        if (type === 'url') {
            el.value = 'https://caqa.edu.ye/portal/reference';
            dispatchFieldEvents(el);
            return true;
        }

        if (type === 'tel') {
            el.value = (ctx.user && ctx.user.phone) || '777123456';
            dispatchFieldEvents(el);
            return true;
        }

        if (type === 'number' || name.includes('score') || name.includes('amount') || name.includes('count') || name.includes('days') || name.includes('capacity') || name.includes('hours')) {
            const minVal = el.min !== '' ? parseFloat(el.min) : 0;
            const maxVal = el.max !== '' ? parseFloat(el.max) : null;
            const stepAttr = el.step || '';
            const isDecimal = stepAttr === 'any' || stepAttr.includes('.');
            let ratio = preset.ratio || 0.80;
            if (preset.tone === 'mixed') {
                const wave = [0.86, 0.72, 0.54, 0.78, 0.60];
                ratio = wave[fieldIndex % wave.length];
            }

            let val;
            if (maxVal !== null && !isNaN(maxVal) && maxVal > 0) {
                val = minVal + (maxVal - minVal) * ratio;
                val = isDecimal ? Number(val.toFixed(2)) : Math.round(val);
                if (val > maxVal) val = maxVal;
                if (val < minVal) val = minVal;
            } else if (name.includes('amount') || name.includes('yer') || name.includes('cost') || name.includes('fee')) {
                val = 150000;
            } else if (name.includes('days')) {
                val = 7;
            } else if (name.includes('year')) {
                val = parseInt((ctx.dates && ctx.dates.year) || '2026', 10);
            } else if (name.includes('capacity') || name.includes('students')) {
                val = 40;
            } else if (name.includes('phd') || name.includes('doctor')) {
                val = preset.tone === 'weak' ? 1 : (preset.tone === 'excellent' ? 5 : 3);
            } else if (name.includes('master')) {
                val = preset.tone === 'weak' ? 6 : 1;
            } else if (name.includes('ta') || name.includes('assistant')) {
                val = 4;
            } else {
                val = isDecimal ? Number((10 * ratio).toFixed(2)) : Math.max(1, Math.round(10 * ratio));
            }
            el.value = String(val);
            dispatchFieldEvents(el);
            return true;
        }

        // Textareas & Text Inputs
        const inst = (ctx.entity && ctx.entity.institution_name) || 'جامعة صنعاء';
        const col = (ctx.entity && ctx.entity.college_name) || 'كلية الحاسوب وتكنولوجيا المعلومات';
        const prog = (ctx.entity && ctx.entity.program_name) || 'بكالوريوس الذكاء الاصطناعي';
        const userFull = (ctx.user && ctx.user.full_name) || 'د. مسؤول الجودة';
        const refSuffix = (ctx.dates && ctx.dates.ref_suffix) || '1042';
        const year = (ctx.dates && ctx.dates.year) || '2026';

        if (tag === 'textarea') {
            if (name.includes('strength')) el.value = getToneNarrative(preset, 'strengths', ctx);
            else if (name.includes('weak') || name.includes('gap') || name.includes('deficien')) el.value = getToneNarrative(preset, 'weaknesses', ctx);
            else if (name.includes('recommend') || name.includes('improv') || name.includes('corrective')) el.value = getToneNarrative(preset, 'recommendations', ctx);
            else if (name.includes('note') || name.includes('comment') || name.includes('reason')) el.value = getToneNarrative(preset, 'notes', ctx);
            else el.value = getToneNarrative(preset, 'summary', ctx);
            dispatchFieldEvents(el);
            return true;
        }

        // Single-line text inputs
        if (name.includes('payment_reference') || name.includes('voucher') || name.includes('receipt')) {
            el.value = `CBY-CAQA-${year}-${refSuffix}`;
        } else if (name.includes('academic_year')) {
            el.value = (ctx.dates && ctx.dates.academic_year) || `${year}/${parseInt(year, 10) + 1}`;
        } else if (name.includes('phone') || name.includes('mobile')) {
            el.value = (ctx.user && ctx.user.phone) || '777123456';
        } else if (name.includes('email')) {
            el.value = (ctx.user && ctx.user.email) || 'quality@caqa.edu.ye';
        } else if (name.includes('coordinator') || name.includes('recipient_name') || name.includes('chair') || name.includes('head') || name.includes('director') || name.includes('name')) {
            if (name.includes('facility') || name.includes('lab')) {
                el.value = `معمل التخصص والتطبيق العملي الحديث — ${col}`;
            } else if (name.includes('program') || name.includes('entity')) {
                el.value = prog;
            } else if (name.includes('college')) {
                el.value = col;
            } else if (name.includes('institution') || name.includes('university')) {
                el.value = inst;
            } else {
                el.value = userFull;
            }
        } else if (name.includes('location') || name.includes('address') || name.includes('venue')) {
            el.value = `${inst} — ${col} (${(ctx.entity && ctx.entity.institution_governorate) || 'صنعاء'})`;
        } else if (name.includes('attachment') || name.includes('ref') || name.includes('code')) {
            el.value = `REF-${year}-${refSuffix}`;
        } else if (name.includes('title') || name.includes('subject') || name.includes('headline')) {
            el.value = `ملف وتقرير رسمي — ${prog} (${inst}) للعام ${year}`;
        } else {
            el.value = `بيان موثّق — ${prog} (${inst})`;
        }
        dispatchFieldEvents(el);
        return true;
    }

    function fillForm(formEl, preset, ctx, cycle) {
        const elements = Array.from(formEl.querySelectorAll('input, select, textarea'));
        let count = 0;
        elements.forEach((el, idx) => {
            if (fillSingleField(el, preset, ctx, idx, cycle)) count += 1;
        });
        showToast(`تمت التعبئة الذكية (${preset.label}) — ${count} حقلاً جاهزاً للمراجعة والحفظ.`, 'success');
        return count;
    }

    function clearForm(formEl) {
        const elements = Array.from(formEl.querySelectorAll('input, select, textarea'));
        let count = 0;
        elements.forEach((el) => {
            if (el.disabled || el.readOnly) return;
            const type = (el.type || '').toLowerCase();
            if (type === 'hidden' || type === 'submit' || type === 'button' || type === 'reset') return;
            if (type === 'checkbox' || type === 'radio') {
                el.checked = false;
            } else if (type === 'file') {
                el.value = '';
            } else if (el.tagName.toLowerCase() === 'select') {
                el.selectedIndex = 0;
            } else {
                el.value = '';
            }
            dispatchFieldEvents(el);
            count += 1;
        });
        showToast(`تم تفريغ (${count}) حقلاً.`, 'secondary');
    }

    // =========================================================================
    // 4. Lightweight Non-Intrusive UI Injection
    // =========================================================================
    function showToast(msg, variant) {
        let holder = document.getElementById('caqaAutofillToastBox');
        if (!holder) {
            holder = document.createElement('div');
            holder.id = 'caqaAutofillToastBox';
            holder.style.cssText = 'position:fixed;bottom:56px;left:18px;z-index:1085;max-width:390px;';
            document.body.appendChild(holder);
        }
        const el = document.createElement('div');
        el.className = `alert alert-${variant || 'success'} py-2 px-3 shadow-sm mb-2 small fw-bold d-flex align-items-center justify-content-between`;
        el.innerHTML = `<span><i class="fa-solid fa-wand-magic-sparkles me-1"></i> ${msg}</span>`;
        holder.appendChild(el);
        setTimeout(() => el.remove(), 3500);
    }

    function isEligibleForm(form) {
        if (!form || form.dataset.noAutofill === 'true') return false;
        const method = (form.getAttribute('method') || 'get').toLowerCase();
        if (method !== 'post') return false;
        const action = form.getAttribute('action') || '';
        if (SKIP_ACTION_PATTERNS.some(re => re.test(action))) return false;
        if (form.closest('#caqaAiDrawer') || form.closest('#caqaAiWidget')) return false;

        const editable = Array.from(form.querySelectorAll('input, select, textarea')).filter(el => {
            if (el.disabled || el.readOnly) return false;
            const t = (el.type || '').toLowerCase();
            return !['hidden', 'submit', 'button', 'reset', 'password'].includes(t);
        });
        return editable.length >= 1;
    }

    function createDropdownButton(presets, onPick, onClear, compact) {
        const wrap = document.createElement('div');
        wrap.className = 'btn-group caqa-autofill-control d-print-none';
        wrap.style.cssText = compact ? 'margin-inline-end: 6px; position: relative;' : 'position: relative;';

        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = compact
            ? 'btn btn-outline-success btn-sm dropdown-toggle fw-bold'
            : 'btn btn-success btn-sm dropdown-toggle fw-bold shadow-sm';
        btn.setAttribute('data-bs-toggle', 'dropdown');
        btn.setAttribute('aria-expanded', 'false');
        btn.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles me-1"></i> ✨ تعبئة ذكية';

        const menu = document.createElement('ul');
        menu.className = 'dropdown-menu dropdown-menu-end shadow-lg border-0 small text-end';
        menu.style.minWidth = '285px';
        menu.style.zIndex = '1090';

        // Offline / dynamic fallback if Bootstrap Dropdown JS isn't available
        btn.addEventListener('click', (e) => {
            if (typeof window.bootstrap === 'undefined' || !window.bootstrap.Dropdown) {
                e.preventDefault();
                e.stopPropagation();
                const isOpen = menu.classList.contains('show');
                document.querySelectorAll('.caqa-autofill-control .dropdown-menu.show').forEach((m) => m.classList.remove('show'));
                if (!isOpen) menu.classList.add('show');
            }
        });

        presets.forEach(p => {
            const li = document.createElement('li');
            const a = document.createElement('a');
            a.className = 'dropdown-item py-2 fw-semibold';
            a.href = '#';
            a.textContent = p.label;
            a.addEventListener('click', (e) => {
                e.preventDefault();
                menu.classList.remove('show');
                onPick(p);
            });
            li.appendChild(a);
            menu.appendChild(li);
        });

        const div = document.createElement('li');
        div.innerHTML = '<hr class="dropdown-divider my-1">';
        menu.appendChild(div);

        const clearLi = document.createElement('li');
        const clearA = document.createElement('a');
        clearA.className = 'dropdown-item py-1 text-danger';
        clearA.href = '#';
        clearA.innerHTML = '<i class="fa-solid fa-eraser me-1"></i> تفريغ الحقول';
        clearA.addEventListener('click', (e) => {
            e.preventDefault();
            menu.classList.remove('show');
            onClear();
        });
        clearLi.appendChild(clearA);
        menu.appendChild(clearLi);

        wrap.appendChild(btn);
        wrap.appendChild(menu);
        return wrap;
    }

    document.addEventListener('click', (e) => {
        if (!e.target.closest('.caqa-autofill-control')) {
            document.querySelectorAll('.caqa-autofill-control .dropdown-menu.show').forEach((m) => m.classList.remove('show'));
        }
    });

    function fillAllPageForms(forms, path, preset, ctx) {
        let total = 0;
        forms.forEach((f) => {
            const c = detectCycle(path, f.getAttribute('action') || '');
            const els = Array.from(f.querySelectorAll('input, select, textarea'));
            els.forEach((el, idx) => {
                if (fillSingleField(el, preset, ctx, idx, c)) total += 1;
            });
        });
        showToast(`تمت التعبئة الذكية (${preset.label}) — ${total} حقلاً في ${forms.length} نموذج جاهز للمراجعة والحفظ.`, 'success');
    }

    function injectControls(ctx) {
        const path = window.location.pathname;
        const forms = Array.from(document.querySelectorAll('form')).filter(isEligibleForm);
        if (!forms.length) return;

        // 1. Per-form button: clearly visible at the top of multi-field forms (and next to submit for compact inline forms)
        forms.forEach((form) => {
            if (form.dataset.caqaAutofillBound === '1') return;
            form.dataset.caqaAutofillBound = '1';

            const cycle = detectCycle(path, form.getAttribute('action') || '');
            const presets = getPresetsForCycle(cycle);
            const control = createDropdownButton(
                presets,
                (preset) => fillForm(form, preset, ctx, cycle),
                () => clearForm(form),
                true
            );

            const editableCount = Array.from(form.querySelectorAll('input, select, textarea')).filter(el => {
                if (el.disabled || el.readOnly) return false;
                const t = (el.type || '').toLowerCase();
                return !['hidden', 'submit', 'button', 'reset', 'password'].includes(t);
            }).length;

            const submitBtn = form.querySelector('button[type="submit"], input[type="submit"]');
            if (editableCount >= 3 || !submitBtn || !submitBtn.parentElement || submitBtn.classList.contains('w-100')) {
                const bar = document.createElement('div');
                bar.className = 'd-flex align-items-center justify-content-between flex-wrap gap-2 mb-3 p-2 rounded border d-print-none';
                bar.style.cssText = 'background:linear-gradient(135deg,#f0fdf4 0%,#ecfdf5 100%);border-color:#86efac !important;';
                const hint = document.createElement('span');
                hint.className = 'small fw-bold text-success';
                hint.innerHTML = '<i class="fa-solid fa-wand-magic-sparkles me-1"></i> مساعد التعبئة السريعة الاختياري (يملأ الحقول للمراجعة دون إرسال تلقائي)';
                bar.appendChild(hint);
                bar.appendChild(control);
                form.insertBefore(bar, form.firstChild);
            } else {
                submitBtn.parentElement.insertBefore(control, submitBtn);
            }
        });

        const pageCycle = detectCycle(path, '');
        const pagePresets = getPresetsForCycle(pageCycle);

        // 2. Top Global Back-Bar Slot (visible immediately at the top of EVERY editable page!)
        const backBarInner = document.querySelector('.caqa-global-back-bar > div');
        if (backBarInner && !document.getElementById('caqaTopAutofillWrap')) {
            const topWrap = document.createElement('div');
            topWrap.id = 'caqaTopAutofillWrap';
            topWrap.className = 'd-flex align-items-center gap-2 d-print-none';
            const topCtrl = createDropdownButton(
                pagePresets,
                (preset) => fillAllPageForms(forms, path, preset, ctx),
                () => forms.forEach((f) => clearForm(f)),
                false
            );
            topWrap.appendChild(topCtrl);
            backBarInner.appendChild(topWrap);
        }

        // 3. Floating quick-access bar above the bottom news ticker (always reachable while scrolling!)
        if (!document.getElementById('caqaPageAutofillBar')) {
            const bar = document.createElement('div');
            bar.id = 'caqaPageAutofillBar';
            bar.className = 'd-print-none';
            bar.style.cssText =
                'position:fixed;bottom:46px;left:18px;z-index:1065;background:rgba(11,31,58,0.96);' +
                'color:#fff;padding:6px 12px;border-radius:12px;box-shadow:0 8px 24px rgba(0,0,0,0.28);' +
                'display:flex;align-items:center;gap:8px;border:1.5px solid #C59B27;';

            const lbl = document.createElement('span');
            lbl.className = 'small fw-bold';
            lbl.innerHTML = forms.length > 1
                ? `<i class="fa-solid fa-bolt text-warning me-1"></i> تعبئة الصفحة (${forms.length} نماذج):`
                : '<i class="fa-solid fa-bolt text-warning me-1"></i> مساعد التعبئة:';

            const pageCtrl = createDropdownButton(
                pagePresets,
                (preset) => fillAllPageForms(forms, path, preset, ctx),
                () => forms.forEach((f) => clearForm(f)),
                false
            );
            pageCtrl.classList.add('dropup');

            bar.appendChild(lbl);
            bar.appendChild(pageCtrl);
            document.body.appendChild(bar);
        }
    }

    // =========================================================================
    // 5. Public Extensible API & Bootstrap
    // =========================================================================
    window.CAQASmartAutofill = {
        registerCycleAdapter: function (cycleName, adapterObj) {
            cycleAdapters[cycleName] = adapterObj;
        },
        detectCycle,
        fillForm,
        clearForm,
        attachSampleFile,
    };

    function bootAutofill() {
        const url = `/accounts/api/autofill-context/?path=${encodeURIComponent(window.location.pathname)}`;
        const fallbackCtx = {
            enabled: true,
            user: { full_name: 'مسؤول الجودة', email: 'quality@caqa.edu.ye', phone: '777123456' },
            entity: { institution_name: 'جامعة صنعاء', college_name: 'كلية الحاسوب وتكنولوجيا المعلومات', program_name: 'البرنامج الأكاديمي', institution_governorate: 'أمانة العاصمة — صنعاء' },
            people: { president: 'أ.د. رئيس الجامعة', dean: 'أ.د. عميد الكلية', quality_officer: 'أ.د. عميد مركز الجودة' },
            dates: { today: new Date().toISOString().slice(0, 10), year: String(new Date().getFullYear()), academic_year: '2026/2027', ref_suffix: '2026' },
        };
        fetch(url, { credentials: 'same-origin' })
            .then((r) => (r.ok ? r.json() : fallbackCtx))
            .then((ctx) => {
                if (ctx && ctx.enabled === false) return;
                injectControls(ctx || fallbackCtx);
            })
            .catch(() => {
                injectControls(fallbackCtx);
            });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bootAutofill);
    } else {
        bootAutofill();
    }
})();
