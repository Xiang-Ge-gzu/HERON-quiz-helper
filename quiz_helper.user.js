// ==UserScript==
// @name         网页习题搜答案（法宣在线 / 通用）
// @namespace    https://quiz-helper.local
// @version      1.0.0
// @description  自动识别网页上的单选/多选/判断题，联网搜索答案，支持高亮、一键填入与纠错记忆
// @author       quiz-helper
// @match        *://*/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_addStyle
// @connect      127.0.0.1
// @connect      localhost
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';

  if (window.__QH_LOADED__) return;
  window.__QH_LOADED__ = true;
  try {
    console.log('[网页习题搜答案] 脚本开始加载', location.href);
    document.documentElement.setAttribute('data-qh-loaded', '1');
  } catch (e) {
    /* ignore */
  }

  /* ======================= 基础工具 ======================= */

  const norm = (s) => String(s == null ? '' : s).replace(/[\s\u3000\u00a0]+/g, ' ').trim();

  const normLetter = (ch) => {
    const code = ch.charCodeAt(0);
    return code >= 0xff21 && code <= 0xff3a ? String.fromCharCode(code - 0xff21 + 65) : ch.toUpperCase();
  };

  const esc = (s) =>
    String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const escapeRe = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

  const store = {
    get(key, fallback) {
      try {
        const value = typeof GM_getValue === 'function' ? GM_getValue(key) : localStorage.getItem(key);
        return value === undefined || value === null ? fallback : value;
      } catch (e) {
        return fallback;
      }
    },
    set(key, value) {
      try {
        if (typeof GM_setValue === 'function') GM_setValue(key, value);
        else localStorage.setItem(key, String(value));
      } catch (e) {
        /* ignore */
      }
    }
  };

  const settings = {
    server: store.get('qh_server', 'http://127.0.0.1:8765'),
    autoSearch: store.get('qh_auto_search', true),
    autoFill: store.get('qh_auto_fill', false),
    autoNext: store.get('qh_auto_next', false)
  };

  const isVisible = (node) => {
    if (!node || !node.getBoundingClientRect) return false;
    const rect = node.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    const style = window.getComputedStyle(node);
    return style.visibility !== 'hidden' && style.display !== 'none' && style.opacity !== '0';
  };

  const toast = (message, kind) => {
    let box = document.getElementById('qh-toast');
    if (!box) {
      box = document.createElement('div');
      box.id = 'qh-toast';
      document.documentElement.appendChild(box);
    }
    box.textContent = message;
    box.dataset.kind = kind || 'info';
    box.classList.add('qh-show');
    clearTimeout(toast._timer);
    toast._timer = setTimeout(() => box.classList.remove('qh-show'), 2200);
  };

  /* ======================= 样式 ======================= */

  const CSS = `
  #qh-fab{position:fixed!important;right:18px!important;bottom:18px!important;z-index:2147483646!important;
    display:flex!important;align-items:center!important;gap:6px!important;padding:9px 14px!important;
    border-radius:999px!important;background:#2563eb!important;color:#fff!important;font:600 13px/1.2 -apple-system,
    "Segoe UI","Microsoft YaHei",sans-serif!important;box-shadow:0 6px 18px rgba(37,99,235,.35)!important;
    cursor:pointer!important;user-select:none!important;opacity:.92!important;transition:transform .15s,opacity .15s!important}
  #qh-fab:hover{opacity:1!important;transform:translateY(-1px)!important}
  #qh-fab.qh-has{background:#0f9d58!important;box-shadow:0 6px 18px rgba(15,157,88,.35)!important}
  #qh-fab .qh-fab-n{background:rgba(255,255,255,.22)!important;border-radius:999px!important;padding:1px 6px!important;font-size:12px!important}
  #qh-panel{position:fixed!important;right:18px!important;bottom:74px!important;z-index:2147483647!important;
    width:392px!important;max-width:calc(100vw - 24px)!important;max-height:74vh!important;display:flex!important;flex-direction:column!important;
    background:#fff!important;color:#111827!important;border:1px solid #e5e7eb!important;border-radius:14px!important;
    box-shadow:0 18px 50px rgba(15,23,42,.22)!important;font:13px/1.55 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif!important;
    overflow:hidden!important}
  #qh-panel.qh-hidden{display:none!important}
  #qh-panel *{box-sizing:border-box!important}
  #qh-panel button{font-family:inherit!important}
  .qh-head{display:flex!important;align-items:center!important;justify-content:space-between!important;gap:8px!important;
    padding:11px 13px!important;border-bottom:1px solid #eef0f3!important;background:#fafbfc!important}
  .qh-title{font-weight:700!important;font-size:14px!important;color:#111827!important;white-space:nowrap!important}
  .qh-title small{font-weight:500!important;color:#6b7280!important;margin-left:6px!important;font-size:12px!important}
  .qh-head-actions{display:flex!important;align-items:center!important;gap:8px!important}
  .qh-toggle{display:flex!important;align-items:center!important;gap:4px!important;color:#4b5563!important;font-size:12px!important;cursor:pointer!important;user-select:none!important}
  .qh-toggle input{margin:0!important;cursor:pointer!important}
  .qh-icon{width:26px!important;height:26px!important;border:1px solid #e5e7eb!important;background:#fff!important;
    border-radius:7px!important;cursor:pointer!important;color:#374151!important;font-size:16px!important;line-height:1!important;padding:0!important}
  .qh-icon:hover{background:#f3f4f6!important}
  .qh-banner{margin:10px 12px 0!important;padding:9px 10px!important;border-radius:9px!important;background:#fff7ed!important;
    border:1px solid #fed7aa!important;color:#9a3412!important;font-size:12px!important;line-height:1.5!important}
  .qh-banner b{font-weight:700!important}
  .qh-banner button{margin-left:8px!important;border:1px solid #fdba74!important;background:#fff!important;border-radius:6px!important;
    padding:2px 8px!important;cursor:pointer!important;color:#9a3412!important;font-size:12px!important}
  #qh-list{overflow-y:auto!important;padding:4px 12px 12px!important;flex:1!important}
  .qh-card{border:1px solid #e5e7eb!important;border-radius:11px!important;padding:10px 11px!important;margin:9px 0!important;background:#fff!important}
  .qh-card.qh-ok{border-color:#bbf7d0!important}
  .qh-meta{display:flex!important;align-items:center!important;gap:7px!important;margin-bottom:5px!important}
  .qh-type{background:#eef2ff!important;color:#3730a3!important;border-radius:5px!important;padding:1px 6px!important;font-size:11px!important;font-weight:600!important}
  .qh-num{color:#9ca3af!important;font-size:11px!important}
  .qh-conf{margin-left:auto!important;font-size:11px!important;font-weight:700!important}
  .qh-conf.high{color:#047857!important}
  .qh-conf.mid{color:#b45309!important}
  .qh-conf.low{color:#b91c1c!important}
  .qh-stem{color:#111827!important;font-size:13px!important;line-height:1.6!important;white-space:pre-wrap!important;word-break:break-word!important}
  .qh-opts{margin:6px 0 0!important;display:flex!important;flex-direction:column!important;gap:2px!important}
  .qh-opt{color:#4b5563!important;font-size:12.5px!important;line-height:1.45!important;padding:1px 0!important;word-break:break-word!important}
  .qh-opt.qh-picked{color:#047857!important;font-weight:700!important;background:#ecfdf5!important;border-radius:5px!important;padding:1px 5px!important}
  .qh-ans{margin-top:8px!important;border-radius:8px!important;padding:7px 9px!important;font-size:13px!important;
    background:#ecfdf5!important;border:1px solid #a7f3d0!important;color:#065f46!important}
  .qh-ans.qh-weak{background:#fffbeb!important;border-color:#fde68a!important;color:#92400e!important}
  .qh-ans.qh-none{background:#f3f4f6!important;border-color:#e5e7eb!important;color:#4b5563!important}
  .qh-ans b{font-size:15px!important;font-weight:800!important;margin-right:5px!important}
  .qh-why{margin-top:4px!important;color:#6b7280!important;font-size:11.5px!important;line-height:1.5!important}
  .qh-actions{display:flex!important;gap:6px!important;margin-top:8px!important;flex-wrap:wrap!important;align-items:center!important}
  .qh-btn{border:1px solid #d1d5db!important;background:#f9fafb!important;color:#374151!important;border-radius:6px!important;
    padding:4px 9px!important;font-size:12px!important;cursor:pointer!important;line-height:1.3!important}
  .qh-btn:hover{background:#f3f4f6!important}
  .qh-btn.qh-primary{background:#2563eb!important;border-color:#2563eb!important;color:#fff!important}
  .qh-btn.qh-primary:hover{background:#1d4ed8!important}
  .qh-btn:disabled{opacity:.45!important;cursor:not-allowed!important}
  .qh-spin{color:#2563eb!important;font-size:12px!important}
  .qh-evidence{margin-top:7px!important;font-size:12px!important;color:#6b7280!important}
  .qh-evidence summary{cursor:pointer!important;color:#4b5563!important;user-select:none!important}
  .qh-frag{background:#f9fafb!important;border-left:3px solid #d1d5db!important;padding:4px 7px!important;margin:5px 0!important;
    border-radius:3px!important;color:#4b5563!important;word-break:break-word!important;line-height:1.5!important}
  .qh-src{display:block!important;color:#2563eb!important;text-decoration:none!important;margin:3px 0!important;
    overflow:hidden!important;text-overflow:ellipsis!important;white-space:nowrap!important}
  .qh-src:hover{text-decoration:underline!important}
  .qh-fix{display:flex!important;gap:5px!important;flex-wrap:wrap!important;margin-top:7px!important;
    background:#f8fafc!important;border:1px dashed #cbd5e1!important;border-radius:8px!important;padding:7px!important}
  .qh-fix button{border:1px solid #cbd5e1!important;background:#fff!important;border-radius:6px!important;padding:3px 8px!important;
    font-size:12px!important;cursor:pointer!important}
  .qh-fix button.qh-on{background:#2563eb!important;color:#fff!important;border-color:#2563eb!important}
  #qh-foot{display:flex!important;flex-direction:column!important;gap:4px!important;
    padding:8px 12px!important;border-top:1px solid #eef0f3!important;background:#fafbfc!important;font-size:11.5px!important;color:#6b7280!important}
  .qh-foot-row{display:flex!important;align-items:center!important;justify-content:space-between!important;gap:8px!important;width:100%!important}
  .qh-foot-links{justify-content:flex-end!important;gap:12px!important}
  #qh-foot .qh-link{color:#2563eb!important;cursor:pointer!important;text-decoration:none!important}
  #qh-empty{color:#6b7280!important;font-size:12.5px!important;line-height:1.7!important;padding:18px 6px!important;text-align:center!important}
  #qh-toast{position:fixed!important;left:50%!important;bottom:96px!important;transform:translate(-50%,8px)!important;z-index:2147483647!important;
    background:rgba(17,24,39,.92)!important;color:#fff!important;border-radius:8px!important;padding:8px 14px!important;
    font:600 12.5px/1.4 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif!important;opacity:0!important;
    pointer-events:none!important;transition:opacity .18s,transform .18s!important}
  #qh-toast.qh-show{opacity:1!important;transform:translate(-50%,0)!important}
  `;

  const addStyle = (css) => {
    if (typeof GM_addStyle === 'function') {
      GM_addStyle(css);
      return;
    }
    const style = document.createElement('style');
    style.textContent = css;
    (document.head || document.documentElement).appendChild(style);
  };

  /* ======================= 题目识别 ======================= */

  const TYPE_RE = /^(?:[（(【\[]\s*)?(单项选择题|多项选择题|不定项选择题|单选题|多选题|判断题|单选|多选|判断)\s*(?:[）)】\]]|\d*\s*分)?$/;
  const NUM_RE = /^[（(]?\s*(\d{1,3})\s*[.、．)）]\s*/;
  const NOISE_RE = /^(上一题|下一题|上题|下题|提交|交卷|答题卡|返回|保存|下一步|开始考试|剩余时间|考试时间|已答|未答|查看答案|收起|展开|登录|注册|第?\d+\s*\/\s*\d+|\d+\s*\/\s*\d+|第\d+题|共\d+题|\d+分|满分\d*|单选题|多选题|判断题)$/;

  function normType(word) {
    if (!word) return '';
    if (/多/.test(word)) return '多选';
    if (/判断/.test(word)) return '判断';
    if (/单选/.test(word)) return '单选';
    if (/不定项/.test(word)) return '';
    return '';
  }

  function parseOptionLine(line) {
    const cleanText = (text) => norm(text).replace(/^[.、．:：]+\s*/, '');
    let match = /^([A-HＡ-Ｈ])\s*[.、．:：)]\s*(.+)$/.exec(line);
    if (match) return { label: normLetter(match[1]), text: cleanText(match[2]) };
    match = /^([A-HＡ-Ｈ])\s+([\u4e00-\u9fa5《][^\n]{0,90})$/.exec(line);
    if (match) return { label: normLetter(match[1]), text: cleanText(match[2]) };
    return null;
  }

  function splitInlineOptions(line) {
    if (line.length < 8 || line.length > 500) return [];
    const re = /(?:^|[\s，,;；])([A-HＡ-Ｈ])\s*[.、．:：]\s*/g;
    const matches = Array.from(line.matchAll(re));
    if (matches.length < 2) return [];
    const parts = [];
    let previous = '';
    for (let i = 0; i < matches.length; i += 1) {
      const label = normLetter(matches[i][1]);
      if (previous && label <= previous) continue;
      const start = matches[i].index + matches[i][0].length;
      const end = i + 1 < matches.length ? matches[i + 1].index : line.length;
      const text = line.slice(start, end).replace(/^[\s，,;；、]+/, '').trim();
      if (!text) continue;
      parts.push(label + '. ' + text);
      previous = label;
    }
    return parts.length >= 2 ? parts : [];
  }

  function preprocessLines(lines) {
    const out = [];
    for (let i = 0; i < lines.length; i += 1) {
      const line = lines[i];
      const inline = splitInlineOptions(line);
      if (inline.length >= 2) {
        out.push(...inline);
        continue;
      }
      if (/^[A-HＡ-Ｈ]\s*[.、．:：]?$/.test(line) && i + 1 < lines.length) {
        const next = lines[i + 1];
        if (!parseOptionLine(next) && next.length <= 200 && !TYPE_RE.test(next)) {
          const separator = /[.、．:：]\s*$/.test(line) ? ' ' : '. ';
          out.push(line + separator + next);
          i += 1;
          continue;
        }
      }
      out.push(line);
    }
    return out;
  }

  function docTextLines(doc) {
    const body = doc.body || doc.documentElement;
    if (!body) return [];
    const hidden = [];
    const panel = doc.getElementById('qh-panel');
    if (panel && panel.style.display !== 'none') {
      hidden.push([panel, panel.style.display]);
      panel.style.display = 'none';
    }
    const fab = doc.getElementById('qh-fab');
    if (fab && fab.style.display !== 'none') {
      hidden.push([fab, fab.style.display]);
      fab.style.display = 'none';
    }
    let text = '';
    try {
      text = body.innerText || '';
    } finally {
      hidden.forEach(([node, display]) => {
        node.style.display = display;
      });
    }
    return text
      .split(/\n+/)
      .map((line) => norm(line))
      .filter((line) => line.length > 0);
  }

  function cleanStem(text) {
    let result = norm(text);
    result = result.replace(
      /[（(【\[]\s*(单项选择题|多项选择题|不定项选择题|单选题|多选题|判断题|单选|多选|判断)\s*[）)】\]]/g,
      ''
    );
    result = result.replace(
      /^[（(【\[]?\s*(单项选择题|多项选择题|不定项选择题|单选题|多选题|判断题|单选|多选|判断)\s*[）)】\]]?\s*/,
      ''
    );
    result = result.replace(/^[（(]?\s*\d{1,3}\s*[.、．)）]\s*/, '');
    return result.trim();
  }

  function collectDocs() {
    const docs = [];
    const seen = new Set();
    const walk = (win) => {
      let doc;
      try {
        doc = win.document;
      } catch (e) {
        return;
      }
      if (!doc || seen.has(doc)) return;
      seen.add(doc);
      docs.push(doc);
      let frames = [];
      try {
        frames = Array.from(doc.querySelectorAll('iframe,frame'));
      } catch (e) {
        return;
      }
      frames.forEach((frame) => {
        if (!isVisible(frame)) return;
        try {
          if (frame.contentWindow && frame.contentDocument) walk(frame.contentWindow);
        } catch (e) {
          /* 跨域忽略 */
        }
      });
    };
    walk(window);
    return docs;
  }

  function detectDomType(options, doc) {
    const inputs = Array.from(doc.querySelectorAll('input[type=radio],input[type=checkbox]')).filter(isVisible);
    if (!inputs.length) return '';
    let checkboxes = 0;
    for (const option of options) {
      const input = closestInputForText(option.text, doc);
      if (input) {
        if (input.type === 'checkbox') checkboxes += 1;
      }
    }
    if (checkboxes > 0) return '多选';
    if (doc.querySelector('input[type=radio]:checked')) return '单选';
    return '';
  }

  function scanDoc(doc) {
    const lines = preprocessLines(docTextLines(doc));
    const questions = [];

    for (let i = 0; i < lines.length; i += 1) {
      const first = parseOptionLine(lines[i]);
      if (!first) continue;

      const options = [first];
      let j = i + 1;
      while (j < lines.length) {
        const option = parseOptionLine(lines[j]);
        if (!option) break;
        if (option.label <= options[options.length - 1].label) break;
        if (option.text.length > 220) break;
        options.push(option);
        j += 1;
      }
      if (options.length < 2) {
        i = j - 1;
        continue;
      }

      const stemParts = [];
      let type = '';
      let k = i - 1;
      let steps = 0;
      while (k >= 0 && steps < 12) {
        const line = lines[k];
        if (parseOptionLine(line)) break;
        const typeMatch = TYPE_RE.exec(line);
        if (typeMatch) {
          type = normType(typeMatch[1]);
          break;
        }
        const numMatch = NUM_RE.exec(line);
        if (numMatch) {
          stemParts.unshift(line.replace(NUM_RE, '').trim());
          // 题型标签常出现在题号上方，再往上瞄一行
          if (!type && k - 1 >= 0) {
            const above = TYPE_RE.exec(lines[k - 1]);
            if (above) type = normType(above[1]);
          }
          break;
        }
        if (NOISE_RE.test(line)) break;
        if (line.length < 2) break;
        stemParts.unshift(line);
        k -= 1;
        steps += 1;
        if (stemParts.join('').length > 600) break;
      }

      const quickType = /(单选题|多选题|判断题|多项选择题|单项选择题)/.exec(stemParts.join(' '));
      if (!type && quickType) type = normType(quickType[1]);

      const stem = cleanStem(stemParts.join(' '));
      if (stem.length < 6) {
        i = j - 1;
        continue;
      }

      const question = { stem, options, type, doc };
      if (!question.type) {
        if (/多选|多项选择/.test(question.stem)) question.type = '多选';
        else if (/判断/.test(question.stem)) question.type = '判断';
        else {
          const texts = options.map((o) => o.text).join('|');
          if (options.length <= 2 && /^(正确|错误|对|错|是|否|√|×)/.test(texts)) question.type = '判断';
          else question.type = detectDomType(options, doc) || '';
        }
      }
      if (!question.type) question.type = '单选';

      questions.push(question);
      i = j - 1;
    }
    return questions;
  }

  function keyOf(question) {
    return (
      norm(question.stem) +
      '||' +
      question.options.map((o) => o.label + ':' + o.text).join('|') +
      '||' +
      question.type
    );
  }

  function scanAll() {
    const fresh = [];
    for (const doc of collectDocs()) {
      try {
        fresh.push(...scanDoc(doc));
      } catch (e) {
        /* 单个框架识别失败不影响其他 */
      }
    }
    const seen = new Set();
    const merged = [];
    for (const question of fresh) {
      const key = keyOf(question);
      if (seen.has(key)) continue;
      seen.add(key);
      const old = state.questions.find((item) => keyOf(item) === key);
      if (old) {
        old.doc = question.doc;
        merged.push(old);
      } else {
        question.id = ++state.seq;
        question.status = 'idle';
        question.result = null;
        question.error = '';
        merged.push(question);
      }
    }
    state.questions = merged.slice(0, 40);
  }

  /* ======================= 选控件 / 填入 ======================= */

  function controlLabel(input, doc) {
    if (input.id) {
      try {
        const label = doc.querySelector('label[for="' + CSS.escape(input.id) + '"]');
        if (label) return norm(label.innerText);
      } catch (e) {
        /* ignore */
      }
    }
    const wrap = input.closest('label');
    if (wrap) return norm(wrap.innerText);
    const aria = input.getAttribute('aria-label');
    if (aria) return norm(aria);
    let parent = input.parentElement;
    let depth = 0;
    while (parent && depth < 5) {
      const text = norm(parent.innerText);
      if (text && text.length <= 160) return text;
      parent = parent.parentElement;
      depth += 1;
    }
    return '';
  }

  function textScore(labelText, option) {
    if (!labelText) return 0;
    const cleaned = norm(labelText).replace(/^[A-HＡ-Ｈ][.、．:：]?\s*/, '');
    if (cleaned === option.text) return 3;
    if (option.text.length >= 2 && cleaned.includes(option.text)) return 2;
    if (option.text.length >= 4 && option.text.includes(cleaned) && cleaned.length >= 2) return 1.5;
    return 0;
  }

  function closestInputForText(text, doc) {
    const inputs = Array.from(doc.querySelectorAll('input[type=radio],input[type=checkbox]')).filter(isVisible);
    let best = null;
    let bestScore = 0;
    for (const input of inputs) {
      const score = textScore(controlLabel(input, doc), { text });
      if (score > bestScore) {
        bestScore = score;
        best = input;
      }
    }
    return bestScore >= 2 ? best : null;
  }

  function depthOf(node) {
    let depth = 0;
    let parent = node;
    while (parent && parent.parentElement) {
      depth += 1;
      parent = parent.parentElement;
    }
    return depth;
  }

  function clickableForOption(option, docs) {
    let best = null;
    let bestDepth = -1;
    for (const doc of docs) {
      let nodes = [];
      try {
        nodes = Array.from(doc.querySelectorAll('label,li,div,span,a,td,p,button'));
      } catch (e) {
        continue;
      }
      for (const node of nodes) {
        if (node.closest && node.closest('#qh-panel')) continue;
        if (!isVisible(node)) continue;
        const text = norm(node.innerText);
        if (!text || text.length > 130) continue;
        let hit = text === option.text;
        if (!hit) {
          const pattern = new RegExp('^' + escapeRe(option.label) + '\\s*[.、．:：)）]?\\s*' + escapeRe(option.text));
          hit = pattern.test(text);
        }
        if (!hit) continue;
        const depth = depthOf(node);
        if (depth > bestDepth) {
          best = node;
          bestDepth = depth;
        }
      }
    }
    return best;
  }

  function fillOption(question, letter) {
    const option = question.options.find((item) => item.label === letter);
    if (!option) return false;
    const docs = question.doc ? [question.doc] : collectDocs();

    for (const doc of docs) {
      const inputs = Array.from(doc.querySelectorAll('input[type=radio],input[type=checkbox]')).filter(isVisible);
      let best = null;
      let bestScore = 0;
      for (const input of inputs) {
        const labelText = controlLabel(input, doc);
        let score = textScore(labelText, option);
        if (input.value && input.value.toUpperCase() === option.label) score += 0.5;
        if (score > bestScore) {
          bestScore = score;
          best = input;
        }
      }
      if (best && bestScore >= 2) {
        best.click();
        if (!best.checked) {
          const label = best.id
            ? doc.querySelector('label[for="' + CSS.escape(best.id) + '"]')
            : best.closest('label');
          if (label) label.click();
        }
        if (!best.checked) {
          best.checked = true;
          best.dispatchEvent(new Event('input', { bubbles: true }));
          best.dispatchEvent(new Event('change', { bubbles: true }));
        }
        return true;
      }
    }

    const node = clickableForOption(option, docs);
    if (node) {
      node.click();
      return true;
    }
    return false;
  }

  function isControlDisabled(node) {
    if (!node) return true;
    if (node.disabled) return true;
    if (node.getAttribute && node.getAttribute('aria-disabled') === 'true') return true;
    const cls = String(node.className || '');
    if (/(^|\s)(disabled|is-disabled)(\s|$)/i.test(cls)) return true;
    const style = window.getComputedStyle ? window.getComputedStyle(node) : null;
    if (style && (style.pointerEvents === 'none' || Number(style.opacity) === 0)) return true;
    return false;
  }

  function findNextControl() {
    const pattern = /^(下一题|下一頁|下一页|下一道|下一个|Next)(\s*[>›»→])?$/i;
    let best = null;
    let bestScore = -1;
    for (const doc of collectDocs()) {
      let nodes = [];
      try {
        nodes = Array.from(
          doc.querySelectorAll(
            'button,a,[role="button"],input[type="button"],input[type="submit"],span,div,li'
          )
        );
      } catch (e) {
        continue;
      }
      for (const node of nodes) {
        if (node.closest && node.closest('#qh-panel')) continue;
        if (!isVisible(node)) continue;
        const control = node.closest
          ? node.closest('button,a,[role="button"],input') || node
          : node;
        if (isControlDisabled(control)) continue;
        const text = norm(
          control.innerText ||
            control.value ||
            (control.getAttribute && control.getAttribute('title')) ||
            (control.getAttribute && control.getAttribute('aria-label')) ||
            ''
        );
        if (!text || text.length > 14 || !pattern.test(text)) continue;
        let score = 0;
        if (/^下一题$/.test(text)) score += 5;
        if (control.tagName === 'BUTTON' || control.tagName === 'A') score += 2;
        if (control.getAttribute && control.getAttribute('role') === 'button') score += 1;
        if (score > bestScore) {
          best = control;
          bestScore = score;
        }
      }
    }
    return best;
  }

  function maybeAutoNext(question) {
    if (!settings.autoNext) return;
    if (state.questions.length > 1) {
      toast('当前页有多道题，已跳过自动下一题', 'warn');
      return;
    }
    const now = Date.now();
    const guard = 1500;
    if (now - state.lastAutoNext < guard) {
      if (!state.pendingAutoNext) {
        state.pendingAutoNext = true;
        setTimeout(() => {
          state.pendingAutoNext = false;
          maybeAutoNext(question);
        }, guard - (now - state.lastAutoNext) + 50);
      }
      return;
    }
    const button = findNextControl();
    if (!button) return;
    state.lastAutoNext = now;
    const currentKey = keyOf(question);
    setTimeout(() => {
      try {
        if (!button.isConnected || isControlDisabled(button)) return;
        const latest = state.questions[0];
        if (latest && keyOf(latest) !== currentKey) return;
        button.click();
      } catch (e) {
        /* ignore */
      }
    }, 1000);
  }

  function fillQuestion(question) {
    const result = question.result;
    if (!result || !Array.isArray(result.answer) || !result.answer.length) {
      toast('这道题还没有答案', 'warn');
      return 0;
    }
    let filled = 0;
    for (const letter of result.answer) {
      if (fillOption(question, letter)) filled += 1;
    }
    if (filled) toast('已填入 ' + result.answer.join(' / '), 'ok');
    else toast('没有找到可点击的选项，请手动选择', 'warn');
    if (filled && filled >= result.answer.length) maybeAutoNext(question);
    return filled;
  }

  /* ======================= 联网请求 ======================= */

  function api(path, payload, method) {
    const url = settings.server.replace(/\/+$/, '') + path;
    const body = payload ? JSON.stringify(payload) : null;
    const httpMethod = method || (payload ? 'POST' : 'GET');
    return new Promise((resolve, reject) => {
      const onText = (text) => {
        try {
          resolve(JSON.parse(text));
        } catch (e) {
          reject(new Error('本地服务返回的内容无法解析'));
        }
      };
      if (typeof GM_xmlhttpRequest === 'function') {
        GM_xmlhttpRequest({
          method: httpMethod,
          url,
          headers: payload ? { 'Content-Type': 'application/json' } : undefined,
          data: body || undefined,
          timeout: 50000,
          onload: (response) => {
            if (response.status >= 200 && response.status < 300) onText(response.responseText);
            else reject(new Error('本地服务返回 HTTP ' + response.status));
          },
          onerror: () => reject(new Error('无法连接本地服务，请先启动 start.bat')),
          ontimeout: () => reject(new Error('搜索超时，请重试'))
        });
      } else {
        fetch(url, {
          method: httpMethod,
          headers: payload ? { 'Content-Type': 'application/json' } : undefined,
          body: body || undefined
        })
          .then((response) => response.text())
          .then(onText)
          .catch(() => reject(new Error('无法连接本地服务，请先启动 start.bat')));
      }
    });
  }

  async function checkServer() {
    try {
      const data = await api('/api/health', null, 'GET');
      state.serverOk = !!(data && data.ok);
      state.cacheTotal = (data && data.cache && data.cache.total) || 0;
    } catch (e) {
      state.serverOk = false;
    }
    updateServerLine();
    updateBanner();
  }

  let searchChain = Promise.resolve();

  function enqueueSearch(question, refresh) {
    searchChain = searchChain
      .then(() => searchQuestion(question, refresh))
      .catch(() => {
        /* 单题失败不阻塞队列 */
      });
    return searchChain;
  }

  async function searchQuestion(question, refresh) {
    if (question.status === 'loading') return;
    question.status = 'loading';
    question.error = '';
    updateCard(question);
    try {
      const data = await api('/api/answer', {
        question: question.stem,
        options: question.options,
        type: question.type,
        refresh: !!refresh
      });
      if (!data || !data.ok) throw new Error((data && data.error) || '搜索失败');
      question.result = data;
      question.status = 'done';
      state.serverOk = true;
      state.cacheTotal = (state.cacheTotal || 0) + (data.cached ? 0 : 1);
      if (settings.autoFill && data.answer && data.answer.length) {
        fillQuestion(question);
      } else if (settings.autoNext && (!data.answer || !data.answer.length)) {
        toast('没有拿到答案，已跳过本题', 'warn');
        maybeAutoNext(question);
      }
    } catch (e) {
      question.status = 'error';
      question.error = (e && e.message) || String(e);
      if (/无法连接|HTTP/.test(question.error)) state.serverOk = false;
    }
    updateServerLine();
    updateBanner();
    updateCard(question);
    updateFab();
  }

  /* ======================= 界面 ======================= */

  const state = {
    questions: [],
    seq: 0,
    serverOk: null,
    cacheTotal: 0,
    panelOpen: false,
    moTimer: 0,
    lastAutoNext: 0,
    pendingAutoNext: false
  };

  let fabEl = null;
  let panelEl = null;

  function ensureUi() {
    if (fabEl) return;
    addStyle(CSS);

    fabEl = document.createElement('div');
    fabEl.id = 'qh-fab';
    fabEl.title = 'Alt+Q 打开 / 关闭';
    fabEl.innerHTML = '<span>🔍</span><span>搜答案</span><span class="qh-fab-n" style="display:none"></span>';
    fabEl.addEventListener('click', togglePanel);
    document.documentElement.appendChild(fabEl);

    panelEl = document.createElement('div');
    panelEl.id = 'qh-panel';
    panelEl.className = 'qh-hidden';
    panelEl.innerHTML = `
      <div class="qh-head">
        <div class="qh-title">习题搜答案 <small id="qh-count"></small></div>
        <div class="qh-head-actions">
          <label class="qh-toggle"><input type="checkbox" id="qh-auto"> 自动搜</label>
          <label class="qh-toggle"><input type="checkbox" id="qh-autofill"> 自动填</label>
          <button class="qh-icon" id="qh-rescan" title="重新识别题目">↻</button>
          <button class="qh-icon" id="qh-close" title="关闭">×</button>
        </div>
      </div>
      <div id="qh-banner-wrap"></div>
      <div id="qh-list"></div>
      <div id="qh-foot">
        <div class="qh-foot-row">
          <label class="qh-toggle"><input type="checkbox" id="qh-autonext"> 自动下一题</label>
          <span id="qh-server">检查本地服务…</span>
        </div>
        <div class="qh-foot-row qh-foot-links">
          <a class="qh-link" id="qh-search-all">搜全部</a>
          <a class="qh-link" id="qh-fill-all">全部填入</a>
          <a class="qh-link" id="qh-open-console">控制台</a>
        </div>
      </div>`;
    document.documentElement.appendChild(panelEl);

    panelEl.querySelector('#qh-auto').checked = !!settings.autoSearch;
    panelEl.querySelector('#qh-auto').addEventListener('change', (event) => {
      settings.autoSearch = event.target.checked;
      store.set('qh_auto_search', settings.autoSearch);
    });
    panelEl.querySelector('#qh-autofill').checked = !!settings.autoFill;
    panelEl.querySelector('#qh-autofill').addEventListener('change', (event) => {
      settings.autoFill = event.target.checked;
      store.set('qh_auto_fill', settings.autoFill);
    });
    panelEl.querySelector('#qh-autonext').checked = !!settings.autoNext;
    panelEl.querySelector('#qh-autonext').addEventListener('change', (event) => {
      settings.autoNext = event.target.checked;
      store.set('qh_auto_next', settings.autoNext);
    });
    panelEl.querySelector('#qh-close').addEventListener('click', closePanel);
    panelEl.querySelector('#qh-rescan').addEventListener('click', () => {
      scanAll();
      renderList();
      autoSearchIdle(2);
    });
    panelEl.querySelector('#qh-fill-all').addEventListener('click', fillAll);
    panelEl.querySelector('#qh-search-all').addEventListener('click', () => {
      const targets = state.questions
        .filter((q) => q.status === 'idle' || q.status === 'error')
        .slice(0, 20);
      if (!targets.length) {
        toast('没有待搜索的题目', 'warn');
        return;
      }
      targets.forEach((q) => enqueueSearch(q));
      toast('开始搜索 ' + targets.length + ' 题', 'info');
    });
    panelEl.querySelector('#qh-open-console').addEventListener('click', () => {
      window.open(settings.server, '_blank');
    });
    const serverNode = panelEl.querySelector('#qh-server');
    serverNode.style.cursor = 'pointer';
    serverNode.title = '点击修改本地服务地址';
    serverNode.addEventListener('click', () => {
      const input = window.prompt('本地服务地址（改端口后填这里）', settings.server);
      if (!input) return;
      const value = input.trim().replace(/\/+$/, '');
      if (!/^https?:\/\//.test(value)) {
        toast('地址要以 http:// 开头', 'warn');
        return;
      }
      settings.server = value;
      store.set('qh_server', value);
      state.serverOk = null;
      updateServerLine();
      checkServer();
    });
  }

  function updateFab() {
    if (!fabEl) return;
    const badge = fabEl.querySelector('.qh-fab-n');
    if (state.questions.length) {
      fabEl.classList.add('qh-has');
      badge.style.display = '';
      badge.textContent = String(state.questions.length);
    } else {
      fabEl.classList.remove('qh-has');
      badge.style.display = 'none';
    }
  }

  function updateServerLine() {
    const node = panelEl && panelEl.querySelector('#qh-server');
    if (!node) return;
    if (state.serverOk === null) {
      node.textContent = '检查本地服务…';
    } else if (state.serverOk) {
      node.textContent = '本地服务已连接 · 缓存 ' + (state.cacheTotal || 0) + ' 题';
      node.style.color = '#047857';
    } else {
      node.textContent = '本地服务未连接';
      node.style.color = '#b91c1c';
    }
  }

  function updateBanner() {
    const wrap = panelEl && panelEl.querySelector('#qh-banner-wrap');
    if (!wrap) return;
    if (state.serverOk === false) {
      if (wrap.querySelector('.qh-banner')) return;
      const banner = document.createElement('div');
      banner.className = 'qh-banner';
      banner.innerHTML =
        '<b>本地服务未启动。</b>双击文件夹里的 <b>start.bat</b>（或运行 python server.py），看到控制台窗口后再搜索。' +
        '<button id="qh-retry">重试</button>';
      banner.querySelector('#qh-retry').addEventListener('click', () => {
        state.serverOk = null;
        updateServerLine();
        checkServer();
      });
      wrap.appendChild(banner);
    } else {
      wrap.innerHTML = '';
    }
  }

  function togglePanel() {
    if (state.panelOpen) closePanel();
    else openPanel();
  }

  function autoSearchIdle(limit) {
    if (!settings.autoSearch) return;
    state.questions
      .filter((question) => question.status === 'idle')
      .slice(0, limit)
      .forEach((question) => enqueueSearch(question));
  }

  function openPanel() {
    ensureUi();
    state.panelOpen = true;
    panelEl.classList.remove('qh-hidden');
    scanAll();
    renderList();
    updateFab();
    checkServer();
    autoSearchIdle(3);
  }

  function closePanel() {
    state.panelOpen = false;
    if (panelEl) panelEl.classList.add('qh-hidden');
  }

  function confidenceClass(confidence) {
    if (confidence >= 0.72) return 'high';
    if (confidence >= 0.45) return 'mid';
    return 'low';
  }

  function renderList() {
    if (!panelEl) return;
    const list = panelEl.querySelector('#qh-list');
    const count = panelEl.querySelector('#qh-count');
    list.innerHTML = '';
    count.textContent = state.questions.length ? '识别到 ' + state.questions.length + ' 题' : '未识别到题目';
    if (!state.questions.length) {
      const empty = document.createElement('div');
      empty.id = 'qh-empty';
      empty.innerHTML =
        '没有识别到题目。<br>如果是考试页，点右上角 <b>↻</b> 重新识别；<br>也可以选中题目文字后按 <b>Alt+S</b> 搜索。';
      list.appendChild(empty);
      updateServerLine();
      return;
    }
    for (const question of state.questions) {
      list.appendChild(buildCard(question));
    }
    updateServerLine();
  }

  function buildCard(question) {
    const card = document.createElement('div');
    card.className = 'qh-card';
    card.dataset.qid = String(question.id);
    question._el = card;
    renderCardInto(card, question);
    return card;
  }

  function updateCard(question) {
    if (question._el && question._el.isConnected) renderCardInto(question._el, question);
    else if (state.panelOpen) renderList();
  }

  function renderCardInto(card, question) {
    const result = question.result;
    const status = question.status || 'idle';
    const answer = (result && result.answer) || [];
    const answerText = (result && result.answer_texts) || [];
    const confidence = (result && result.confidence) || 0;
    const confLabel = (result && result.confidence_label) || '';
    const picked = new Set(answer);

    card.className = 'qh-card' + (status === 'done' && answer.length ? ' qh-ok' : '');

    const optionsHtml = question.options
      .map(
        (option) =>
          '<div class="qh-opt' +
          (picked.has(option.label) ? ' qh-picked' : '') +
          '"><b>' +
          esc(option.label) +
          '.</b> ' +
          esc(option.text) +
          '</div>'
      )
      .join('');

    let answerHtml = '';
    if (status === 'loading') {
      answerHtml = '<div class="qh-ans qh-none"><span class="qh-spin">正在联网搜索答案…</span></div>';
    } else if (status === 'error') {
      answerHtml = '<div class="qh-ans qh-none">' + esc(question.error || '搜索失败') + '</div>';
    } else if (result) {
      if (answer.length) {
        const cls = result.confidence >= 0.45 ? '' : ' qh-weak';
        answerHtml =
          '<div class="qh-ans' +
          cls +
          '"><b>' +
          esc(answer.join(' / ')) +
          '</b>' +
          esc(answerText.join(' / ')) +
          (result.cached ? ' <span style="font-weight:400;color:#6b7280">（缓存）</span>' : '') +
          '</div>';
      } else {
        answerHtml = '<div class="qh-ans qh-none">没有搜到明确答案，可查看下面的候选和来源。</div>';
      }
    }

    let evidenceHtml = '';
    if (result && (result.snippets || result.sources)) {
      const snippets = (result.snippets || []).map((frag) => '<div class="qh-frag">' + esc(frag) + '</div>').join('');
      const sources = (result.sources || [])
        .slice(0, 4)
        .map((source) =>
          source.url
            ? '<a class="qh-src" target="_blank" rel="noreferrer" href="' + esc(source.url) + '">' + esc(source.title) + '</a>'
            : '<span class="qh-src" style="color:#6b7280">' + esc(source.title) + '</span>'
        )
        .join('');
      const ranking = (result.ranking || [])
        .slice(0, 4)
        .map((item) => esc(item.label) + ' ' + esc(item.score))
        .join('　');
      evidenceHtml =
        '<details class="qh-evidence"><summary>证据 / 来源</summary>' +
        (ranking ? '<div style="margin-top:5px;color:#9ca3af">候选得分：' + ranking + '</div>' : '') +
        snippets +
        sources +
        '</details>';
    }

    const fixHtml = question.fix
      ? '<div class="qh-fix">' +
        question.options
          .map(
            (option) =>
              '<button data-fix="' +
              esc(option.label) +
              '" class="' +
              (question.fix.has(option.label) ? 'qh-on' : '') +
              '">' +
              esc(option.label) +
              '. ' +
              esc(option.text.slice(0, 10)) +
              '</button>'
          )
          .join('') +
        '<button data-fix-save="1" style="border-color:#2563eb;color:#2563eb">保存</button>' +
        '<button data-fix-cancel="1">取消</button></div>'
      : '';

    const sourceHtml =
      result && result.source === 'llm'
        ? '<span class="qh-type" style="background:#ede9fe!important;color:#5b21b6!important">DeepSeek</span>'
        : '';
    const confHtml =
      result && confLabel && answer.length
        ? '<span class="qh-conf ' + confidenceClass(confidence) + '">' + esc(confLabel) + ' ' + Number(confidence).toFixed(2) + '</span>'
        : '';

    card.innerHTML =
      '<div class="qh-meta"><span class="qh-type">' +
      esc(question.type || '题目') +
      '</span><span class="qh-num">#' +
      esc(question.id) +
      '</span>' +
      sourceHtml +
      confHtml +
      '</div>' +
      '<div class="qh-stem">' +
      esc(question.stem) +
      '</div>' +
      '<div class="qh-opts">' +
      optionsHtml +
      '</div>' +
      answerHtml +
      (result && result.reason ? '<div class="qh-why">' + esc(result.reason) + '</div>' : '') +
      evidenceHtml +
      fixHtml +
      '<div class="qh-actions">' +
      '<button class="qh-btn" data-act="search">' +
      (status === 'done' ? '重新搜' : '搜索答案') +
      '</button>' +
      '<button class="qh-btn qh-primary" data-act="fill"' +
      (answer.length ? '' : ' disabled') +
      '>填入</button>' +
      '<button class="qh-btn" data-act="copy">复制</button>' +
      '<button class="qh-btn" data-act="fix">纠错</button>' +
      '</div>';

    card.querySelector('[data-act="search"]').addEventListener('click', () => enqueueSearch(question, true));
    card.querySelector('[data-act="fill"]').addEventListener('click', () => fillQuestion(question));
    card.querySelector('[data-act="copy"]').addEventListener('click', () => copyQuestion(question));
    card.querySelector('[data-act="fix"]').addEventListener('click', () => {
      if (question.fix) {
        question.fix = null;
      } else {
        question.fix = new Set((question.result && question.result.answer) || []);
      }
      renderCardInto(card, question);
    });

    if (question.fix) {
      card.querySelectorAll('[data-fix]').forEach((button) => {
        button.addEventListener('click', () => {
          const label = button.getAttribute('data-fix');
          if (question.fix.has(label)) question.fix.delete(label);
          else question.fix.add(label);
          renderCardInto(card, question);
        });
      });
      const save = card.querySelector('[data-fix-save]');
      if (save) {
        save.addEventListener('click', async () => {
          const labels = Array.from(question.fix || []);
          if (!labels.length) {
            toast('至少选择一个正确选项', 'warn');
            return;
          }
          try {
            const data = await api('/api/feedback', {
              question: question.stem,
              options: question.options,
              type: question.type,
              correct: labels
            });
            if (data && data.ok) {
              question.result = data;
              question.status = 'done';
              question.fix = null;
              renderCardInto(card, question);
              toast('已记住正确答案', 'ok');
            } else {
              toast('保存失败：' + ((data && data.error) || '未知错误'), 'warn');
            }
          } catch (e) {
            toast(e.message || '保存失败', 'warn');
          }
        });
      }
      const cancel = card.querySelector('[data-fix-cancel]');
      if (cancel) {
        cancel.addEventListener('click', () => {
          question.fix = null;
          renderCardInto(card, question);
        });
      }
    }
  }

  function copyQuestion(question) {
    const result = question.result;
    const lines = [question.stem];
    question.options.forEach((option) => lines.push(option.label + '. ' + option.text));
    if (result && result.answer && result.answer.length) {
      lines.push('答案：' + result.answer.join(' / ') + '（' + (result.answer_texts || []).join(' / ') + '）');
    }
    const text = lines.join('\n');
    const done = () => toast('已复制题目', 'ok');
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
    } else {
      fallbackCopy(text, done);
    }
  }

  function fallbackCopy(text, done) {
    const area = document.createElement('textarea');
    area.value = text;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand('copy');
      done();
    } catch (e) {
      toast('复制失败，请手动选择', 'warn');
    }
    area.remove();
  }

  function fillAll() {
    const targets = state.questions.filter(
      (question) =>
        question.result && question.result.answer && question.result.answer.length
    );
    if (!targets.length) {
      toast('还没有可填入的答案', 'warn');
      return;
    }
    let filled = 0;
    for (const question of targets) {
      for (const letter of question.result.answer) {
        if (fillOption(question, letter)) filled += 1;
      }
    }
    toast(filled ? '已填入 ' + targets.length + ' 题' : '没有找到可点击的选项', filled ? 'ok' : 'warn');
  }

  /* ======================= 手动选择兜底 ======================= */

  function questionFromSelection() {
    let text = '';
    try {
      text = String(window.getSelection ? window.getSelection() : '');
    } catch (e) {
      return null;
    }
    const lines = text
      .split(/\n+/)
      .map((line) => norm(line))
      .filter(Boolean);
    if (lines.length < 2) return null;
    const options = [];
    const stemParts = [];
    for (const line of lines) {
      const option = parseOptionLine(line);
      if (option && options.length < 8) options.push(option);
      else if (!options.length) stemParts.push(line);
    }
    if (options.length < 2) return null;
    const stem = cleanStem(stemParts.join(' '));
    if (stem.length < 6) return null;
    return { stem, options, type: options.length <= 2 ? '判断' : '单选', doc: document };
  }

  function searchSelection() {
    const question = questionFromSelection();
    if (!question) {
      toast('请先在页面上选中题干和选项', 'warn');
      return;
    }
    ensureUi();
    question.id = ++state.seq;
    question.status = 'idle';
    question.result = null;
    question.error = '';
    state.questions.unshift(question);
    if (!state.panelOpen) openPanel();
    renderList();
    enqueueSearch(question);
  }

  /* ======================= 启动 ======================= */

  const isTopFrame = (() => {
    try {
      return window.top === window.self;
    } catch (e) {
      return true;
    }
  })();

  let injectedInFrame = false;
  try {
    injectedInFrame = !!(window.top && window.top.__QH_LOADED__ && window.top !== window.self);
  } catch (e) {
    injectedInFrame = false;
  }
  // 同源子框架由顶层统一扫描；跨域框架各自保留按钮
  if (injectedInFrame) return;

  function boot() {
    try {
      document.documentElement.setAttribute('data-qh-loaded', '1');
    } catch (e) {
      /* ignore */
    }
    ensureUi();
    updateServerLine();

    setTimeout(() => {
      try {
        scanAll();
        updateFab();
        if (state.questions.length) {
          setTimeout(() => toast('发现 ' + state.questions.length + ' 道题，点右下角「搜答案」', 'info'), 400);
        }
      } catch (e) {
        /* ignore */
      }
    }, 1200);

    document.addEventListener('keydown', (event) => {
      if (event.altKey && !event.ctrlKey && !event.metaKey && (event.key === 'q' || event.key === 'Q')) {
        event.preventDefault();
        togglePanel();
      } else if (event.altKey && !event.ctrlKey && !event.metaKey && (event.key === 's' || event.key === 'S')) {
        event.preventDefault();
        const selection = String(window.getSelection ? window.getSelection() : '');
        if (selection.trim().length > 6) {
          searchSelection();
          return;
        }
        ensureUi();
        if (!state.panelOpen) openPanel();
        const first = state.questions.find((q) => q.status === 'idle') || state.questions[0];
        if (first) enqueueSearch(first);
      }
    });

    const observer = new MutationObserver((mutations) => {
      if (!state.panelOpen || !panelEl) return;
      const outside = mutations.some((mutation) => {
        const target = mutation.target;
        const node = target && target.nodeType === 1 ? target : target && target.parentElement;
        if (node && node.closest && node.closest('#qh-panel,#qh-fab,#qh-toast')) return false;
        return true;
      });
      if (!outside) return;
      // 用节流而不是防抖：页面上的倒计时等会不停改 DOM，防抖会被无限重置
      if (state.moTimer) return;
      state.moTimer = setTimeout(() => {
        state.moTimer = 0;
        if (!state.panelOpen) return;
        const before = state.questions.map(keyOf).join('|');
        scanAll();
        const after = state.questions.map(keyOf).join('|');
        renderList();
        updateFab();
        if (settings.autoSearch && before !== after) {
          autoSearchIdle(2);
        }
      }, 900);
    });
    try {
      observer.observe(document.body, { childList: true, subtree: true, characterData: true });
    } catch (e) {
      /* ignore */
    }

    window.__QH = {
      open: openPanel,
      close: closePanel,
      scan: () => {
        scanAll();
        renderList();
        updateFab();
        return state.questions;
      },
      searchFirst: () => {
        const first = state.questions.find((q) => q.status === 'idle');
        if (first) enqueueSearch(first);
        return first;
      },
      state
    };
  }

  function bootSafe() {
    try {
      boot();
    } catch (error) {
      try {
        console.error('[网页习题搜答案] 启动失败', error);
      } catch (e) {
        /* ignore */
      }
      const box = document.createElement('div');
      box.id = 'qh-error';
      box.textContent = '搜答案脚本启动失败：' + ((error && error.message) || error);
      box.style.cssText =
        'position:fixed;left:12px;bottom:12px;z-index:2147483647;background:#b91c1c;color:#fff;' +
        'padding:8px 12px;border-radius:8px;font:13px/1.5 sans-serif;max-width:80vw';
      (document.body || document.documentElement).appendChild(box);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', bootSafe, { once: true });
  } else {
    bootSafe();
  }
})();
