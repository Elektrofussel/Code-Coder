/**
 * Debug-Skript für Code-Coder WebUI
 * Überprüft die Language-Einstellungen und Event-Handler
 */
(function() {
    'use strict';
    
    console.log('=== Code-Coder WebUI Debug ===');
    
    // Warte bis DOM geladen ist
    function runDiagnostics() {
        console.log('\n--- I18n Status ---');
        console.log('window.I18n exists:', !!window.I18n);
        if (window.I18n) {
            console.log('Current locale:', I18n.locale);
            console.log('setLocale function:', typeof I18n.setLocale);
            console.log('applyTranslations function:', typeof I18n.applyTranslations);
        }
        
        console.log('\n--- Language Buttons ---');
        const langBtns = document.querySelectorAll('.lang-btn');
        console.log('Found .lang-btn elements:', langBtns.length);
        langBtns.forEach((btn, i) => {
            console.log(`  Button ${i}:`, btn.dataset.lang, '- aria-pressed:', btn.getAttribute('aria-pressed'), '- active:', btn.classList.contains('active'));
        });
        
        console.log('\n--- Settings Sections ---');
        const settingsSections = document.querySelectorAll('.settings-section');
        console.log('Found .settings-section elements:', settingsSections.length);
        settingsSections.forEach((section, i) => {
            console.log(`  Section ${i}:`, section.id, '- hidden:', section.hidden, '- active:', section.classList.contains('active'));
        });
        
        console.log('\n--- Settings Nav Items ---');
        const navItems = document.querySelectorAll('.settings-nav-item');
        console.log('Found .settings-nav-item elements:', navItems.length);
        navItems.forEach((item, i) => {
            console.log(`  Nav ${i}:`, item.dataset.settings, '- active:', item.classList.contains('active'));
        });
        
        console.log('\n--- Event Listener Test ---');
        // Teste ob I18n.setLocale funktioniert
        if (window.I18n && typeof I18n.setLocale === 'function') {
            console.log('Testing I18n.setLocale("de")...');
            const result = I18n.setLocale('de');
            console.log('Result:', result);
            console.log('New locale:', I18n.locale);
        } else {
            console.error('ERROR: I18n.setLocale is not available!');
        }
        
        console.log('\n--- Checking for Errors ---');
        // Prüfe ob es Fehler in der Konsole gab
        console.log('Diagnostics complete.');
    }
    
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', runDiagnostics);
    } else {
        // Verzögere leicht um sicherzustellen dass alles initialisiert ist
        setTimeout(runDiagnostics, 1000);
    }
    
    // Mache Funktion global verfügbar für manuelle Tests
    window.runCodeCoderDebug = runDiagnostics;
})();
