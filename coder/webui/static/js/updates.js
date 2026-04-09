/**
 * Code-Coder WebUI - Updates Manager
 * Handles update checking and installation UI
 */

class UpdatesManager {
    constructor() {
        this.updateStatus = null;
        this.agentStatus = null;
        this.webuiStatus = null;
        this.isInstalling = false;
        this.sseConnection = null;
    }

    /**
     * Initialize the updates manager
     */
    init() {
        this.bindEvents();
        this.checkAllUpdates();
    }

    /**
     * Bind event handlers
     */
    bindEvents() {
        // Updates tab switching (scoped to updates view)
        const updatesView = document.getElementById('view-updates');
        if (updatesView) {
            updatesView.querySelectorAll('.updates-tab').forEach(tab => {
                tab.addEventListener('click', (e) => {
                    const tabName = e.currentTarget.dataset.tab;
                    this.switchTab(tabName);
                });
            });
        }

        // Check for updates button
        document.getElementById('btn-check-updates')?.addEventListener('click', () => {
            this.checkAllUpdates();
        });

        // Install code-coder update button
        document.getElementById('btn-install-update')?.addEventListener('click', () => {
            this.showInstallConfirmModal();
        });

        // Force install button (when local changes exist)
        document.getElementById('btn-force-install')?.addEventListener('click', () => {
            this.installUpdate(true);
        });

        // Install all agents button
        document.getElementById('btn-install-all-agents')?.addEventListener('click', () => {
            this.installAllAgents();
        });

        // Refresh agents button
        document.getElementById('btn-refresh-agents')?.addEventListener('click', () => {
            this.checkAgentUpdates();
        });

        // Close install modal
        document.getElementById('install-modal-close')?.addEventListener('click', () => {
            this.hideInstallModal();
        });

        document.getElementById('install-modal-cancel')?.addEventListener('click', () => {
            this.hideInstallModal();
        });

        // Confirm install
        document.getElementById('install-modal-confirm')?.addEventListener('click', () => {
            this.installUpdate();
        });
    }

    /**
     * Switch between updates tabs
     */
    switchTab(tabName) {
        const updatesView = document.getElementById('view-updates');
        const panelsContainer = document.getElementById('updates-panels');
        if (!updatesView || !panelsContainer) return;

        // Update tab buttons
        updatesView.querySelectorAll('.updates-tab').forEach(tab => {
            const isActive = tab.dataset.tab === tabName;
            tab.classList.toggle('active', isActive);
            tab.setAttribute('aria-selected', isActive ? 'true' : 'false');
            tab.tabIndex = isActive ? 0 : -1;
        });

        // Update panels
        panelsContainer.querySelectorAll('.dashboard-panel').forEach(panel => {
            const isActive = panel.dataset.panel === tabName;
            panel.classList.toggle('active', isActive);
            if (isActive) {
                panel.removeAttribute('hidden');
            } else {
                panel.setAttribute('hidden', '');
            }
        });

        // Load data for specific tabs
        if (tabName === 'agents') {
            this.checkAgentUpdates();
        } else if (tabName === 'webui') {
            this.checkWebUIStatus();
        } else if (tabName === 'codecoder') {
            this.checkCodeCoderUpdates();
        }
    }

    /**
     * Check all update types
     */
    async checkAllUpdates() {
        await Promise.all([
            this.checkCodeCoderUpdates(),
            this.checkAgentUpdates(),
            this.checkWebUIStatus(),
        ]);
    }

    /**
     * Check for code-coder updates
     */
    async checkCodeCoderUpdates() {
        const container = document.getElementById('codecoder-update-card');
        if (container) {
            container.innerHTML = this.renderLoadingState();
        }

        try {
            const result = await AppState.api.checkCodeCoderUpdates();

            if (result.success) {
                this.updateStatus = result.data;
                this.renderCodeCoderStatus();
            } else {
                this.renderError('Failed to check updates: ' + (result.error || 'Unknown error'));
            }
        } catch (error) {
            console.error('Failed to check updates:', error);
            this.renderError('Failed to check updates: ' + error.message);
        }
    }

    /**
     * Check agent updates
     */
    async checkAgentUpdates() {
        const container = document.getElementById('agents-update-list');
        if (container) {
            container.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i> Checking agents...</div>';
        }

        try {
            const result = await AppState.api.checkAgentUpdates();

            if (result.success) {
                this.agentStatus = result.data;
                this.renderAgentStatus();
            } else {
                this.renderAgentError('Failed to check agents: ' + (result.error || 'Unknown error'));
            }
        } catch (error) {
            console.error('Failed to check agents:', error);
            this.renderAgentError('Failed to check agents: ' + error.message);
        }
    }

    /**
     * Check WebUI status
     */
    async checkWebUIStatus() {
        try {
            const result = await AppState.api.checkWebUIStatus();

            if (result.success) {
                this.webuiStatus = result.data;
                this.renderWebUIStatus();
            }
        } catch (error) {
            console.error('Failed to check WebUI status:', error);
        }
    }

    /**
     * Render loading state
     */
    renderLoadingState() {
        return `
            <div class="loading-state">
                <i class="fas fa-circle-notch fa-spin"></i>
                <span>Checking for updates...</span>
            </div>
        `;
    }

    /**
     * Render code-coder update status
     */
    renderCodeCoderStatus() {
        const container = document.getElementById('codecoder-update-card');
        if (!container || !this.updateStatus) return;

        const {
            current_version,
            remote_version,
            update_available,
            commits_behind,
            has_local_changes,
            error,
            branch,
            maintenance,
            last_update,
        } = this.updateStatus;
        const stashCount = maintenance?.stash_count || 0;
        const recentStashes = maintenance?.recent_stashes || [];
        const lastUpdateSummary = last_update?.status
            ? `
                <div class="status-detail">
                    Last update: ${this.escapeHtml(last_update.status)}
                    ${last_update.post_update_commit ? `· ${this.escapeHtml(last_update.post_update_commit.slice(0, 7))}` : ''}
                    ${last_update.stash_ref ? `· stash ${this.escapeHtml(last_update.stash_ref)}` : ''}
                </div>
            `
            : '';
        const maintenanceSummary = `
            <div class="status-detail">
                Branch ${this.escapeHtml(branch || 'main')}
                ${stashCount > 0 ? `· ${stashCount} recent stashes` : '· no recent stashes'}
                ${maintenance?.projects_file?.project_count >= 0 ? `· ${maintenance.projects_file.project_count} persisted projects` : ''}
            </div>
        `;
        const showRollback = ['failed', 'blocked'].includes(last_update?.status) && last_update?.pre_update_commit;
        const stashListHtml = recentStashes.length > 0 ? `
            <div class="update-stash-list">
                ${recentStashes.map(stash => `
                    <div class="update-stash-item">
                        <div class="update-stash-meta">
                            <strong>${this.escapeHtml(stash.ref)}</strong>
                            <span>${this.escapeHtml(stash.message)}</span>
                        </div>
                        <div class="update-stash-actions">
                            <button class="btn btn-sm btn-secondary" data-action="apply-stash" data-ref="${this.escapeHtml(stash.ref)}">
                                Apply
                            </button>
                            <button class="btn btn-sm btn-danger" data-action="drop-stash" data-ref="${this.escapeHtml(stash.ref)}">
                                Drop
                            </button>
                        </div>
                    </div>
                `).join('')}
            </div>
        ` : '';

        let statusHtml = '';
        let actionsHtml = '';

        if (error) {
            statusHtml = `
                <div class="update-status error">
                    <i class="fas fa-exclamation-circle"></i>
                    <div class="status-info">
                        <span class="status-title">Error checking updates</span>
                        <span class="status-detail">${this.escapeHtml(error)}</span>
                        ${maintenanceSummary}
                        ${lastUpdateSummary}
                    </div>
                </div>
            `;
        } else if (update_available) {
            statusHtml = `
                <div class="update-status available">
                    <i class="fas fa-download"></i>
                    <div class="status-info">
                        <span class="status-title">Update available!</span>
                        <span class="status-detail">
                            Version ${this.escapeHtml(remote_version)} is available 
                            (current: ${this.escapeHtml(current_version)})
                            ${commits_behind > 0 ? `· ${commits_behind} commits behind` : ''}
                            ${has_local_changes ? '· Local changes detected' : ''}
                        </span>
                        ${maintenanceSummary}
                        ${lastUpdateSummary}
                    </div>
                </div>
            `;
            actionsHtml = `
                <button class="btn btn-primary" id="btn-install-update">
                    <i class="fas fa-download"></i>
                    Install Update
                </button>
                <button class="btn btn-secondary" id="btn-cleanup-update-stashes">
                    <i class="fas fa-broom"></i>
                    Cleanup Update Stashes
                </button>
                <button class="btn btn-secondary" id="btn-cleanup-project-registry">
                    <i class="fas fa-database"></i>
                    Cleanup Project Registry
                </button>
                ${showRollback ? `
                    <button class="btn btn-danger" id="btn-rollback-last-update">
                        <i class="fas fa-rotate-left"></i>
                        Rollback Last Update
                    </button>
                ` : ''}
            `;
        } else {
            statusHtml = `
                <div class="update-status up-to-date">
                    <i class="fas fa-check-circle"></i>
                    <div class="status-info">
                        <span class="status-title">Up to date</span>
                        <span class="status-detail">
                            Running version ${this.escapeHtml(current_version)}
                            ${commits_behind > 0 ? `· ${commits_behind} commits behind (same version)` : ''}
                        </span>
                        ${maintenanceSummary}
                        ${lastUpdateSummary}
                    </div>
                </div>
            `;
            actionsHtml = `
                <button class="btn btn-secondary" id="btn-cleanup-update-stashes">
                    <i class="fas fa-broom"></i>
                    Cleanup Update Stashes
                </button>
                <button class="btn btn-secondary" id="btn-cleanup-project-registry">
                    <i class="fas fa-database"></i>
                    Cleanup Project Registry
                </button>
                ${showRollback ? `
                    <button class="btn btn-danger" id="btn-rollback-last-update">
                        <i class="fas fa-rotate-left"></i>
                        Rollback Last Update
                    </button>
                ` : ''}
            `;
        }

        container.innerHTML = `
            <div class="update-card-content">
                ${statusHtml}
                ${stashListHtml}
                <div class="update-actions">
                    ${actionsHtml}
                    <button class="btn btn-secondary" id="btn-check-updates">
                        <i class="fas fa-sync-alt"></i>
                        Check Again
                    </button>
                </div>
            </div>
        `;

        // Re-bind events for new buttons
        document.getElementById('btn-check-updates')?.addEventListener('click', () => {
            this.checkCodeCoderUpdates();
        });
        document.getElementById('btn-install-update')?.addEventListener('click', () => {
            this.showInstallConfirmModal();
        });
        document.getElementById('btn-cleanup-update-stashes')?.addEventListener('click', () => {
            this.cleanupUpdateStashes();
        });
        document.getElementById('btn-cleanup-project-registry')?.addEventListener('click', () => {
            this.cleanupProjectRegistry();
        });
        document.getElementById('btn-rollback-last-update')?.addEventListener('click', () => {
            this.rollbackLastUpdate();
        });
        container.querySelectorAll('[data-action="apply-stash"]').forEach(btn => {
            btn.addEventListener('click', () => this.applyStash(btn.dataset.ref));
        });
        container.querySelectorAll('[data-action="drop-stash"]').forEach(btn => {
            btn.addEventListener('click', () => this.dropStash(btn.dataset.ref));
        });
    }

    /**
     * Render agent status
     */
    renderAgentStatus() {
        const container = document.getElementById('agents-update-list');
        if (!container || !this.agentStatus) return;

        const { agents, installed, configured, total } = this.agentStatus;

        if (agents.length === 0) {
            container.innerHTML = '<div class="empty-state">No agents available</div>';
            return;
        }

        const agentsHtml = agents.map(agent => {
            const statusClass = agent.installed ? 'installed' : 'not-installed';
            const statusIcon = agent.installed ? 'check-circle' : 'circle';
            const statusText = agent.installed 
                ? `Installed (${agent.version || 'unknown version'})` 
                : 'Not installed';

            return `
                <div class="agent-update-item ${statusClass}">
                    <div class="agent-update-info">
                        <span class="agent-name">${this.escapeHtml(agent.display_name || agent.name)}</span>
                        <span class="agent-status">
                            <i class="fas fa-${statusIcon}"></i>
                            ${statusText}
                            ${agent.configured ? '· <span class="configured-badge">Configured</span>' : ''}
                        </span>
                    </div>
                    <div class="agent-update-actions">
                        ${!agent.installed ? `
                            <button class="btn btn-sm btn-primary" 
                                    onclick="UpdatesManager.installAgent('${agent.name}')">
                                <i class="fas fa-download"></i>
                                Install
                            </button>
                        ` : `
                            <button class="btn btn-sm btn-secondary" 
                                    onclick="UpdatesManager.installAgent('${agent.name}')">
                                <i class="fas fa-sync-alt"></i>
                                Update
                            </button>
                        `}
                    </div>
                </div>
            `;
        }).join('');

        container.innerHTML = `
            <div class="agents-update-header">
                <span class="agents-summary">
                    ${installed}/${total} installed · ${configured} configured
                </span>
                <button class="btn btn-sm btn-secondary" id="btn-refresh-agents">
                    <i class="fas fa-sync-alt"></i>
                    Refresh
                </button>
            </div>
            <div class="agents-update-list">
                ${agentsHtml}
            </div>
        `;

        // Re-bind events
        document.getElementById('btn-refresh-agents')?.addEventListener('click', () => {
            this.checkAgentUpdates();
        });
    }

    /**
     * Render WebUI status
     */
    renderWebUIStatus() {
        const container = document.getElementById('webui-status-card');
        if (!container || !this.webuiStatus) return;

        const { installed, version, running, process, dependencies } = this.webuiStatus;

        if (!installed) {
            container.innerHTML = `
                <div class="update-status not-installed">
                    <i class="fas fa-times-circle"></i>
                    <div class="status-info">
                        <span class="status-title">WebUI not installed</span>
                        <span class="status-detail">Run install-coder.sh --with-webui to install</span>
                    </div>
                </div>
            `;
            return;
        }

        const depsStatus = Object.entries(dependencies || {}).map(([dep, status]) => {
            const icon = status === 'ok' ? 'check' : 'times';
            const className = status === 'ok' ? 'ok' : 'missing';
            return `<span class="dep-status ${className}"><i class="fas fa-${icon}"></i> ${dep}</span>`;
        }).join(' ');

        container.innerHTML = `
            <div class="update-status ${running ? 'running' : 'stopped'}">
                <i class="fas fa-${running ? 'play-circle' : 'stop-circle'}"></i>
                <div class="status-info">
                    <span class="status-title">WebUI ${running ? 'running' : 'stopped'}</span>
                    <span class="status-detail">
                        Version ${version || 'unknown'}
                        ${process?.pid ? `· PID: ${process.pid}` : ''}
                    </span>
                    <div class="dependencies-status">
                        Dependencies: ${depsStatus}
                    </div>
                </div>
            </div>
        `;
    }

    /**
     * Render error state
     */
    renderError(message) {
        const container = document.getElementById('codecoder-update-card');
        if (container) {
            container.innerHTML = `
                <div class="update-status error">
                    <i class="fas fa-exclamation-circle"></i>
                    <div class="status-info">
                        <span class="status-title">Error</span>
                        <span class="status-detail">${this.escapeHtml(message)}</span>
                    </div>
                </div>
            `;
        }
    }

    /**
     * Render agent error state
     */
    renderAgentError(message) {
        const container = document.getElementById('agents-update-list');
        if (container) {
            container.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-exclamation-triangle"></i>
                    <p>${this.escapeHtml(message)}</p>
                </div>
            `;
        }
    }

    /**
     * Show install confirmation modal
     */
    showInstallConfirmModal() {
        const modal = document.getElementById('install-modal');
        const content = document.getElementById('install-modal-content');
        
        if (!modal || !content) return;

        const hasLocalChanges = this.updateStatus?.has_local_changes;
        const stashCount = this.updateStatus?.maintenance?.stash_count || 0;
        const lastStashRef = this.updateStatus?.last_update?.stash_ref;
        
        content.innerHTML = `
            <div class="install-confirm-content">
                <p>Are you sure you want to install the update?</p>
                ${hasLocalChanges ? `
                    <div class="warning-box">
                        <i class="fas fa-exclamation-triangle"></i>
                        <span>Local changes detected. They will be stashed during update.</span>
                    </div>
                ` : ''}
                ${stashCount > 0 ? `
                    <div class="warning-box">
                        <i class="fas fa-layer-group"></i>
                        <span>${stashCount} recent stash entries already exist${lastStashRef ? ` · latest tracked stash ${this.escapeHtml(lastStashRef)}` : ''}.</span>
                    </div>
                ` : ''}
                <div class="version-info">
                    <div class="version-row">
                        <span class="version-label">Current:</span>
                        <span class="version-value">${this.escapeHtml(this.updateStatus?.current_version || 'unknown')}</span>
                    </div>
                    <div class="version-row">
                        <span class="version-label">New:</span>
                        <span class="version-value">${this.escapeHtml(this.updateStatus?.remote_version || 'unknown')}</span>
                    </div>
                </div>
            </div>
        `;

        modal.classList.add('active');
    }

    /**
     * Hide install modal
     */
    hideInstallModal() {
        const modal = document.getElementById('install-modal');
        if (modal) {
            modal.classList.remove('active');
        }
        
        // Close SSE connection if active
        if (this.sseConnection) {
            this.sseConnection.close();
            this.sseConnection = null;
        }
    }

    /**
     * Install code-coder update
     */
    async installUpdate(force = false) {
        if (this.isInstalling) return;
        
        this.isInstalling = true;
        const confirmBtn = document.getElementById('install-modal-confirm');
        if (confirmBtn) {
            confirmBtn.disabled = true;
            confirmBtn.innerHTML = '<i class="fas fa-circle-notch fa-spin"></i> Installing...';
        }

        const content = document.getElementById('install-modal-content');
        if (content) {
            content.innerHTML = `
                <div class="install-progress">
                    <div class="progress-header">
                        <i class="fas fa-circle-notch fa-spin"></i>
                        <span>Installing update...</span>
                    </div>
                    <div class="progress-bar">
                        <div class="progress-fill" style="width: 0%"></div>
                    </div>
                    <div class="progress-percent">0%</div>
                    <div class="install-output"></div>
                </div>
            `;
        }

        try {
            const response = await fetch(AppState.api.buildUrl('/updates/install'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ method: 'auto', force }),
            });
            await this.processInstallStreamResponse(response, 'Installation failed');
        } catch (error) {
            console.error('Install failed:', error);
            this.showInstallError('Installation failed: ' + error.message);
        } finally {
            this.isInstalling = false;
        }
    }

    async processInstallStreamResponse(response, fallbackMessage, onEvent = null) {
        if (!response.ok || !response.body) {
            let message = fallbackMessage;
            try {
                const errorPayload = await response.json();
                message = errorPayload.error || errorPayload.message || message;
            } catch {
                const errorText = await response.text().catch(() => '');
                if (errorText) {
                    message = errorText;
                } else if (response.status && response.statusText) {
                    message = `${fallbackMessage}: ${response.status} ${response.statusText}`;
                }
            }
            throw new Error(message);
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();

        while (true) {
            const { done, value } = await reader.read();
            if (done) break;

            const chunk = decoder.decode(value);
            const lines = chunk.split('\n');

            for (const line of lines) {
                if (!line.startsWith('data: ')) {
                    continue;
                }

                const data = line.slice(6).trim();
                if (!data || data === '[DONE]') {
                    continue;
                }

                try {
                    const event = JSON.parse(data);
                    if (onEvent) {
                        onEvent(event);
                    } else {
                        this.handleInstallEvent(event);
                    }
                } catch {
                    // Ignore non-JSON SSE payloads.
                }
            }
        }
    }

    /**
     * Handle install progress event
     */
    handleInstallEvent(event) {
        const outputContainer = document.querySelector('.install-output');
        const progressFill = document.querySelector('.progress-fill');
        const progressPercent = document.querySelector('.progress-percent');

        if (event.percent !== undefined && progressFill && progressPercent) {
            progressFill.style.width = event.percent + '%';
            progressPercent.textContent = event.percent + '%';
        }

        if (event.message && outputContainer) {
            const line = document.createElement('div');
            line.className = `output-line ${event.type}`;
            line.textContent = event.message;
            outputContainer.appendChild(line);
            outputContainer.scrollTop = outputContainer.scrollHeight;
        }

        if (event.type === 'success') {
            const progressHeader = document.querySelector('.progress-header');
            if (progressHeader) {
                progressHeader.innerHTML = '<i class="fas fa-check-circle"></i><span>Installation complete!</span>';
            }
            
            if (event.needs_restart) {
                this.showRestartNotice();
            }
        } else if (event.type === 'error') {
            if (event.requires_force) {
                this.showForceInstallOption();
            } else {
                this.showInstallError(event.message);
            }
        }
    }

    /**
     * Show restart notice
     */
    showRestartNotice() {
        const content = document.getElementById('install-modal-content');
        if (content && !content.querySelector('.restart-notice')) {
            const notice = document.createElement('div');
            notice.className = 'restart-notice';
            notice.innerHTML = `
                <i class="fas fa-info-circle"></i>
                <span>Please restart the WebUI server for changes to take effect.</span>
                <button class="btn btn-primary" id="btn-restart-webui">
                    <i class="fas fa-rotate-right"></i>
                    Restart WebUI
                </button>
            `;
            content.appendChild(notice);
            document.getElementById('btn-restart-webui')?.addEventListener('click', async () => {
                const btn = document.getElementById('btn-restart-webui');
                if (btn) {
                    btn.disabled = true;
                    btn.innerHTML = '<i class="fas fa-circle-notch fa-spin"></i> Restarting...';
                }
                try {
                    const result = await AppState.api.restartWebUI();
                    if (!result.success) throw new Error(result.error || 'Restart failed');
                    Notifications.success('WebUI restart triggered successfully');
                } catch (error) {
                    Notifications.error('Failed to restart WebUI: ' + error.message);
                    if (btn) {
                        btn.disabled = false;
                        btn.innerHTML = '<i class="fas fa-rotate-right"></i> Restart WebUI';
                    }
                }
            });
        }
    }

    /**
     * Show force install option
     */
    showForceInstallOption() {
        const content = document.getElementById('install-modal-content');
        if (content) {
            const actions = document.createElement('div');
            actions.className = 'modal-actions';
            actions.innerHTML = `
                <button class="btn btn-danger" id="btn-force-install">
                    <i class="fas fa-exclamation-triangle"></i>
                    Force Install (overwrite local changes)
                </button>
                <button class="btn btn-secondary" id="install-modal-cancel">
                    Cancel
                </button>
            `;
            content.appendChild(actions);

            document.getElementById('btn-force-install')?.addEventListener('click', () => {
                this.installUpdate(true);
            });
            document.getElementById('install-modal-cancel')?.addEventListener('click', () => {
                this.hideInstallModal();
            });
        }
    }

    /**
     * Show install error
     */
    showInstallError(message) {
        const content = document.getElementById('install-modal-content');
        if (content) {
            const error = document.createElement('div');
            error.className = 'install-error';
            error.innerHTML = `
                <i class="fas fa-times-circle"></i>
                <span>${this.escapeHtml(message)}</span>
            `;
            content.appendChild(error);
        }
    }

    async applyStash(ref) {
        try {
            // Use applyUpdateStash for update stashes (works on code-coder repo)
            const result = await AppState.api.applyUpdateStash(ref, false);
            if (!result.success) throw new Error(result.error || 'Apply failed');
            Notifications.success(`Applied ${ref}`);
            await this.checkCodeCoderUpdates();
        } catch (error) {
            Notifications.error(`Failed to apply ${ref}: ${error.message}`);
        }
    }

    async dropStash(ref) {
        try {
            // Use deleteUpdateStash for update stashes (works on code-coder repo)
            const result = await AppState.api.deleteUpdateStash(ref);
            if (!result.success) throw new Error(result.error || 'Drop failed');
            Notifications.success(`Dropped ${ref}`);
            await this.checkCodeCoderUpdates();
        } catch (error) {
            Notifications.error(`Failed to drop ${ref}: ${error.message}`);
        }
    }

    async cleanupUpdateStashes() {
        try {
            const result = await AppState.api.cleanupUpdateMaintenance({
                prune_update_stashes: true,
                keep_update_stashes: 3,
            });
            const dropped = result.data?.stash_cleanup?.dropped?.length || 0;
            Notifications.success(`Cleanup complete. Dropped ${dropped} old update stashes.`);
            await this.checkCodeCoderUpdates();
        } catch (error) {
            Notifications.error(`Failed to cleanup update stashes: ${error.message}`);
        }
    }

    async cleanupProjectRegistry() {
        try {
            const result = await AppState.api.cleanupUpdateMaintenance({
                cleanup_projects: true,
            });
            const removed = result.data?.project_cleanup?.removed_count || 0;
            Notifications.success(`Project registry cleanup complete. Removed ${removed} stale entries.`);
            await this.checkCodeCoderUpdates();
        } catch (error) {
            Notifications.error(`Failed to cleanup project registry: ${error.message}`);
        }
    }

    async rollbackLastUpdate() {
        try {
            const result = await AppState.api.rollbackLastUpdate();
            if (!result.success) throw new Error(result.error || 'Rollback failed');
            Notifications.success('Rollback attempted. Review the reported state before restarting services.');
            await this.checkCodeCoderUpdates();
        } catch (error) {
            Notifications.error(`Failed to rollback last update: ${error.message}`);
        }
    }

    /**
     * Install a specific agent
     */
    static async installAgent(agentName) {
        const manager = window.updatesManager;
        if (!manager) return;

        // Find the button and show loading state
        const buttons = document.querySelectorAll(`button[onclick*="installAgent('${agentName}')"]`);
        buttons.forEach(btn => {
            btn.disabled = true;
            btn.innerHTML = '<i class="fas fa-circle-notch fa-spin"></i>';
        });

        try {
            const response = await fetch(AppState.api.buildUrl('/updates/agents/install'), {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ agent: agentName }),
            });
            await manager.processInstallStreamResponse(response, `Failed to install ${agentName}`, (event) => {
                if (event.type === 'success') {
                    Notifications.success(`${agentName} installed successfully!`);
                    manager.checkAgentUpdates();
                } else if (event.type === 'error') {
                    Notifications.error(`Failed to install ${agentName}: ${event.message}`);
                    buttons.forEach(btn => {
                        btn.disabled = false;
                        btn.innerHTML = '<i class="fas fa-download"></i> Install';
                    });
                }
            });
        } catch (error) {
            console.error('Agent install failed:', error);
            Notifications.error(`Failed to install ${agentName}: ${error.message}`);
            buttons.forEach(btn => {
                btn.disabled = false;
                btn.innerHTML = '<i class="fas fa-download"></i> Install';
            });
        }
    }

    /**
     * Install all missing agents
     */
    async installAllAgents() {
        if (!this.agentStatus) return;

        const notInstalled = this.agentStatus.agents.filter(a => !a.installed);
        if (notInstalled.length === 0) {
            Notifications.info('All agents are already installed');
            return;
        }

        for (const agent of notInstalled) {
            await UpdatesManager.installAgent(agent.name);
            // Small delay between installations
            await new Promise(resolve => setTimeout(resolve, 500));
        }
    }

    /**
     * Escape HTML special characters
     */
    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
}

// Initialize updates manager when DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    window.updatesManager = new UpdatesManager();
    window.updatesManager.init();
});
