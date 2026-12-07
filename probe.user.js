// ==UserScript==
// @name         测试-脚本是否运行
// @namespace    https://quiz-helper.local/probe
// @version      1.0.0
// @description  只用来测试 Tampermonkey 有没有正常注入脚本
// @match        *://*/*
// @grant        none
// @run-at       document-idle
// ==/UserScript==

(function () {
  'use strict';
  try {
    document.documentElement.setAttribute('data-qh-probe', '1');
    console.log('[probe] Tampermonkey 注入成功：', location.href);
  } catch (e) {
    /* ignore */
  }

  var box = document.createElement('div');
  box.id = 'qh-probe-box';
  box.textContent = '✅ 测试脚本已运行 · Tampermonkey 正常（可以刷新或关闭此提示）';
  box.style.cssText =
    'position:fixed;left:12px;top:12px;z-index:2147483647;background:#16a34a;color:#fff;' +
    'padding:10px 14px;border-radius:8px;font:14px/1.5 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif;' +
    'box-shadow:0 6px 18px rgba(22,163,74,.35)';
  try {
    (document.body || document.documentElement).appendChild(box);
  } catch (e) {
    /* ignore */
  }
})();
