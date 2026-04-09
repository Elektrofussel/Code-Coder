/**
 * Code-Coder WebUI - Agents Management View
 * Agent configuration and testing interface
 */

// ============================================
// Agents View Class
// ============================================
class AgentsView {
    constructor() {
        this.agents = [];
        this.catalog = [];
        this.currentAgent = null;
        this.refreshInterval = null;
        this.init();
    }

    init() {
        this.bindElements();
        this.bindEvents();
    }

    bindElements() {
        // Main elements
        this.container = document.getElementById('agents-container');
        this.grid = document.getElementById('agents-grid');
        this.searchInput = document.getElementById('agents-search');
        this.addButton = document.getElementById('btn-add-agent');
        this.filterSelect = document.getElementById('agents-filter');

        // Agent detail panel
        this.detailPanel = document.getElementById('agent-detail-panel');
        this.detailContent = document.getElementById('agent-detail-content');
        this.closeDetailBtn = document.getElementById('close-agent-detail');

        // Add/Edit modal elements
        this.modal = document.getElementById('agent-modal');
        this.modalTitle = document.getElementById('agent-modal-title');
        this.modalForm = document.getElementById('agent-form');
        this.modalClose = document.getElementById('agent-modal-close');
        this.modalCancel = document.getElementById('agent-modal-cancel');
        this.modalConfirm = document.getElementById('agent-modal-confirm');

        // Test modal elements
        this.testModal = document.getElementById('agent-test-modal');
        this.testContent = document.getElementById('agent-test-content');
        this.testClose = document.getElementById('agent-test-close');
        this.testCancel = document.getElementById('agent-test-cancel');
    }

    bindEvents() {
        // Add agent button
        this.addButton?.addEventListener('click', () => this.showAddAgentModal());

        // Modal events
        this.modalClose?.addEventListener('click', () => this.hideModal());
        this.modalCancel?.addEventListener('click', () => this.hideModal());
        this.modalConfirm?.addEventListener('click', () => this.handleSaveAgent());

        // Test modal events
        this.testClose?.addEventListener('click', () => this.hideTestModal());
        this.testCancel?.addEventListener('click', () => this.hideTestModal());

        // Close detail panel
        this.closeDetailBtn?.addEventListener('click', () => this.hideDetailPanel());

        // Search and filter
        this.searchInput?.addEventListener('input', (e) => this.handleSearch(e.target.value));
        this.filterSelect?.addEventListener('change', () => this.handleFilter());
        document.getElementById('btn-clear-agent-filter')?.addEventListener('click', () => {
            if (this.searchInput) this.searchInput.value = '';
            if (this.filterSelect) this.filterSelect.value = 'all';
            this.renderAgentsList('', 'all');
        });

        // Close modals on overlay click
        this.modal?.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideModal());
        this.testModal?.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideTestModal());

        // Form enter key
        this.modalForm?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter' && e.target.tagName !== 'TEXTAREA') {
                e.preventDefault();
                this.handleSaveAgent();
            }
        });
    }

    // ============================================
    // Data Loading
    // ============================================

    async loadAgents() {
        try {
            const [agentsResponse, catalogResponse] = await Promise.all([
                AppState.api.getAgents(),
                AppState.api.getAgentsCatalog(),
            ]);

            if (agentsResponse.success) {
                this.agents = agentsResponse.data.agents;
            }
            if (catalogResponse.success) {
                this.catalog = catalogResponse.data;
            }

            this.renderAgentsList();
        } catch (error) {
            console.error('Failed to load agents:', error);
            this.showError(`Failed to load agents: ${error.message || 'Please try again.'}`);
        }
    }

    startAutoRefresh() {
        this.stopAutoRefresh();
        let settings = {};
        try {
            settings = JSON.parse(window.SafeStorage?.get('cc-settings') || '{}');
        } catch {}
        if (settings.autoRefresh === false) {
            return;
        }
        const seconds = Number.parseInt(settings.refreshInterval, 10);
        const intervalMs = Number.isFinite(seconds) && seconds >= 5 ? seconds * 1000 : 30000;
        this.refreshInterval = setInterval(() => {
            if (AppState.currentView === 'agents') {
                this.loadAgents();
            }
        }, intervalMs);
    }

    stopAutoRefresh() {
        if (this.refreshInterval) {
            clearInterval(this.refreshInterval);
            this.refreshInterval = null;
        }
    }

    // ============================================
    // Rendering
    // ============================================

    renderAgentsList(filterText = '', filterType = 'all') {
        if (!this.grid) return;

        const filteredAgents = this.filterAgents(this.agents, filterText, filterType);

        if (filteredAgents.length === 0) {
            this.renderEmptyState(filterText);
            return;
        }

        this.grid.innerHTML = filteredAgents.map(agent => this.createAgentCard(agent)).join('');
        
        // Bind card events
        this.bindCardEvents();
    }

    filterAgents(agents, filterText, filterType) {
        let filtered = agents;

        // Filter by type
        if (filterType !== 'all') {
            filtered = filtered.filter(agent => {
                switch (filterType) {
                    case 'configured':
                        return agent.configured;
                    case 'available':
                        return agent.status?.available;
                    case 'ready':
                        return agent.status?.ready;
                    case 'catalog':
                        return !agent.configured;
                    default:
                        return true;
                }
            });
        }

        // Filter by search text
        if (filterText.trim()) {
            const search = filterText.toLowerCase();
            filtered = filtered.filter(agent => 
                agent.name?.toLowerCase().includes(search) ||
                agent.catalog?.support_tier?.toLowerCase().includes(search) ||
                agent.model?.toLowerCase().includes(search)
            );
        }

        return filtered;
    }

    createAgentCard(agent) {
        const status = agent.status || {};
        const catalog = agent.catalog || {};
        
        const statusClass = status.ready ? 'ready' : 
                           status.available ? 'available' : 'unavailable';
        const statusText = status.ready ? t('agents.ready', 'Ready') : 
                          status.available ? t('agents.available', 'Available') : t('agents.notAvailable', 'Not Available');
        
        const supportTier = catalog.support_tier || 'unknown';
        const supportClass = supportTier === 'stable' ? 'success' : 
                            supportTier === 'limited' ? 'warning' : 'info';

        return `
            <div class="agent-card ${agent.configured ? 'configured' : ''} ${statusClass}" data-agent-name="${agent.name}">
                <div class="agent-card-header">
                    <div class="agent-icon">
                        <i class="fas fa-robot"></i>
                    </div>
                    <div class="agent-info">
                        <h3 class="agent-name">${this.escapeHtml(agent.name)}</h3>
                        <div class="agent-badges">
                            <span class="badge-status ${statusClass}">${statusText}</span>
                            <span class="badge-tier ${supportClass}">${supportTier}</span>
                            ${agent.configured ? `<span class="badge-configured">${t('agents.configured', 'Configured')}</span>` : ''}
                        </div>
                    </div>
                </div>
                <div class="agent-card-body">
                    <div class="agent-detail">
                        <i class="fas fa-microchip"></i>
                        <span>${this.escapeHtml(agent.model || catalog.default_model || 'Default')}</span>
                    </div>
                    <div class="agent-detail">
                        <i class="fas fa-terminal"></i>
                        <span>${this.escapeHtml(agent.cmd || catalog.default_cmd || agent.name)}</span>
                    </div>
                    <div class="agent-roles">
                        ${(catalog.role_capabilities || []).map(role => 
                            `<span class="role-tag ${role}">${role}</span>`
                        ).join('')}
                    </div>
                </div>
                <div class="agent-card-footer">
                    <button class="btn btn-secondary btn-details" data-agent-name="${agent.name}">
                        <i class="fas fa-info-circle"></i> ${t('agents.details', 'Details')}
                    </button>
                    <button class="btn btn-primary btn-test" data-agent-name="${agent.name}">
                        <i class="fas fa-plug"></i> ${t('agents.test', 'Test')}
                    </button>
                    ${agent.configured ? `
                        <button class="btn btn-secondary btn-edit" data-agent-name="${agent.name}">
                            <i class="fas fa-edit"></i>
                        </button>
                        <button class="btn btn-danger btn-delete" data-agent-name="${agent.name}">
                            <i class="fas fa-trash"></i>
                        </button>
                    ` : `
                        <button class="btn btn-primary btn-configure" data-agent-name="${agent.name}">
                            <i class="fas fa-plus"></i> ${t('agents.configure', 'Configure')}
                        </button>
                    `}
                </div>
            </div>
        `;
    }

    renderEmptyState(filterText = '') {
        if (!this.grid) return;

        if (filterText) {
            this.grid.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1;">
                    <i class="fas fa-search"></i>
                    <p>${t('agents.noAgentsMatch', 'No agents match your criteria')} "${this.escapeHtml(filterText)}"</p>
                    <button class="btn btn-secondary" onclick="document.getElementById('agents-search').value=''; document.getElementById('agents-search').dispatchEvent(new Event('input'))">
                        ${t('agents.clearFilter', 'Clear Search')}
                    </button>
                </div>
            `;
        } else {
            this.grid.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1;">
                    <i class="fas fa-robot"></i>
                    <p>${t('agents.noAgentsFound', 'No agents found')}</p>
                    <p class="subtitle">${t('agents.noAgentsBody', 'Check your configuration or install agents')}</p>
                </div>
            `;
        }
    }

    showError(message) {
        if (!this.grid) return;
        this.grid.innerHTML = `
            <div class="empty-state" style="grid-column: 1 / -1;">
                <i class="fas fa-exclamation-circle"></i>
                <p>${this.escapeHtml(message)}</p>
                <button class="btn btn-secondary" onclick="AgentsViewInstance.loadAgents()">
                    <i class="fas fa-redo"></i> ${t('agents.retry', 'Retry')}
                </button>
            </div>
        `;
    }

    bindCardEvents() {
        // Details buttons
        this.grid?.querySelectorAll('.btn-details').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const agentName = e.currentTarget.dataset.agentName;
                this.showAgentDetail(agentName);
            });
        });

        // Test buttons
        this.grid?.querySelectorAll('.btn-test').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const agentName = e.currentTarget.dataset.agentName;
                this.testAgent(agentName);
            });
        });

        // Edit buttons
        this.grid?.querySelectorAll('.btn-edit').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const agentName = e.currentTarget.dataset.agentName;
                this.showEditAgentModal(agentName);
            });
        });

        // Delete buttons
        this.grid?.querySelectorAll('.btn-delete').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const agentName = e.currentTarget.dataset.agentName;
                this.deleteAgent(agentName);
            });
        });

        // Configure buttons
        this.grid?.querySelectorAll('.btn-configure').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const agentName = e.currentTarget.dataset.agentName;
                this.showConfigureAgentModal(agentName);
            });
        });
    }

    // ============================================
    // Detail Panel
    // ============================================

    async showAgentDetail(agentName) {
        const fallbackAgent = this.agents.find(a => a.name === agentName);
        if (!fallbackAgent) return;

        this.currentAgent = fallbackAgent;
        this.detailPanel?.classList.add('active');
        this.detailContent.innerHTML = `
            <div class="test-loading">
                <i class="fas fa-circle-notch fa-spin"></i>
                <p>${t('agents.loadingDetails', 'Loading agent details...')}</p>
            </div>
        `;

        let agent = fallbackAgent;
        try {
            const response = await AppState.api.getAgent(agentName);
            if (response?.success && response.data) {
                agent = response.data;
            }
        } catch (error) {
            console.error('Failed to load agent details:', error);
            this.detailContent.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-exclamation-circle"></i>
                    <p>${t('agents.failedDetails', 'Failed to load latest agent details.')}</p>
                    <small>${this.escapeHtml(error.message || 'Please try again.')}</small>
                    <button class="btn btn-secondary" onclick="AgentsViewInstance.showAgentDetail('${this.escapeHtml(agentName)}')">
                        <i class="fas fa-redo"></i> ${t('agents.retry', 'Retry')}
                    </button>
                </div>
            `;
            return;
        }

        this.currentAgent = agent;
        const catalog = agent.catalog || {};
        const status = agent.status || {};

        this.detailContent.innerHTML = `
            <div class="detail-header">
                <div class="detail-icon">
                    <i class="fas fa-robot"></i>
                </div>
                <div class="detail-title">
                    <h2>${this.escapeHtml(agent.name)}</h2>
                    <p class="detail-subtitle">${this.escapeHtml(catalog.support_notes?.[0] || '')}</p>
                </div>
            </div>
            
            <div class="detail-section">
                <h3>${t('agents.status', 'Status')}</h3>
                <div class="detail-status-grid">
                    <div class="status-item ${status.available ? 'success' : 'error'}">
                        <i class="fas fa-${status.available ? 'check-circle' : 'times-circle'}"></i>
                        <span>${t('agents.commandAvailable', 'Command Available')}</span>
                    </div>
                    <div class="status-item ${status.api_key_configured ? 'success' : status.ready ? 'success' : 'warning'}">
                        <i class="fas fa-${status.api_key_configured || status.ready ? 'check-circle' : 'exclamation-triangle'}"></i>
                        <span>${status.api_key_configured ? t('agents.apiKeyConfigured', 'API Key Configured') : t('agents.apiKeyNotRequired', 'API Key Not Required')}</span>
                    </div>
                    <div class="status-item ${status.ready ? 'success' : 'error'}">
                        <i class="fas fa-${status.ready ? 'check-circle' : 'times-circle'}"></i>
                        <span>${t('agents.readyToUse', 'Ready to Use')}</span>
                    </div>
                </div>
            </div>

            <div class="detail-section">
                <h3>${t('agents.configuration', 'Configuration')}</h3>
                <div class="detail-table">
                    <div class="detail-row">
                        <span class="detail-label">${t('agents.command', 'Command')}</span>
                        <span class="detail-value"><code>${this.escapeHtml(agent.cmd || catalog.default_cmd || '-')}</code></span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">${t('agents.model', 'Model')}</span>
                        <span class="detail-value">${this.escapeHtml(agent.model || catalog.default_model || 'Default')}</span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">${t('agents.executionMode', 'Execution Mode')}</span>
                        <span class="detail-value">${this.escapeHtml(agent.execution_mode || catalog.execution_mode || 'Unknown')}</span>
                    </div>
                    <div class="detail-row">
                        <span class="detail-label">${t('agents.supportTier', 'Support Tier')}</span>
                        <span class="detail-value">
                            <span class="badge-tier ${catalog.support_tier === 'stable' ? 'success' : catalog.support_tier === 'limited' ? 'warning' : 'info'}">
                                ${catalog.support_tier || 'unknown'}
                            </span>
                        </span>
                    </div>
                    ${catalog.provider_base_url ? `
                    <div class="detail-row">
                        <span class="detail-label">${t('agents.providerUrl', 'Provider URL')}</span>
                        <span class="detail-value">${this.escapeHtml(catalog.provider_base_url)}</span>
                    </div>
                    ` : ''}
                </div>
            </div>

            <div class="detail-section">
                <h3>${t('agents.capabilities', 'Capabilities')}</h3>
                <div class="detail-capabilities">
                    <div class="capability-item ${catalog.can_orchestrate ? 'has' : 'missing'}">
                        <i class="fas fa-${catalog.can_orchestrate ? 'check' : 'times'}"></i>
                        <span>${t('agents.orchestration', 'Orchestration')}</span>
                    </div>
                    <div class="capability-item ${catalog.can_generate_code ? 'has' : 'missing'}">
                        <i class="fas fa-${catalog.can_generate_code ? 'check' : 'times'}"></i>
                        <span>${t('agents.codeGeneration', 'Code Generation')}</span>
                    </div>
                    <div class="capability-item ${catalog.can_review_code ? 'has' : 'missing'}">
                        <i class="fas fa-${catalog.can_review_code ? 'check' : 'times'}"></i>
                        <span>${t('agents.codeReview', 'Code Review')}</span>
                    </div>
                    <div class="capability-item ${catalog.can_access_workspace ? 'has' : 'missing'}">
                        <i class="fas fa-${catalog.can_access_workspace ? 'check' : 'times'}"></i>
                        <span>${t('agents.workspaceAccess', 'Workspace Access')}</span>
                    </div>
                </div>
            </div>

            ${catalog.selectable_models?.length ? `
            <div class="detail-section">
                <h3>${t('agents.availableModels', 'Available Models')}</h3>
                <div class="model-list">
                    ${catalog.selectable_models.map(m => `
                        <span class="model-tag ${m === (agent.model || catalog.default_model) ? 'active' : ''}">${this.escapeHtml(m)}</span>
                    `).join('')}
                </div>
            </div>
            ` : ''}

            <div class="detail-actions">
                <button class="btn btn-primary" onclick="AgentsViewInstance.testAgent('${agent.name}')">
                    <i class="fas fa-plug"></i> ${t('agents.testConnection', 'Test Connection')}
                </button>
                ${agent.configured ? `
                    <button class="btn btn-secondary" onclick="AgentsViewInstance.showEditAgentModal('${agent.name}')">
                        <i class="fas fa-edit"></i> ${t('agents.editConfiguration', 'Edit Configuration')}
                    </button>
                ` : `
                    <button class="btn btn-primary" onclick="AgentsViewInstance.showConfigureAgentModal('${agent.name}')">
                        <i class="fas fa-plus"></i> ${t('agents.configure', 'Configure')}
                    </button>
                `}
            </div>
        `;

    }

    hideDetailPanel() {
        this.detailPanel?.classList.remove('active');
        this.currentAgent = null;
    }

    // ============================================
    // Actions
    // ============================================

    async testAgent(agentName) {
        this.showTestModal();
        this.testContent.innerHTML = `
            <div class="test-loading">
                <i class="fas fa-circle-notch fa-spin"></i>
                <p>${t('agents.testingConnection', 'Testing agent connection...')}</p>
            </div>
        `;

        try {
            const data = await AppState.api.testAgent(agentName);

            if (data.success) {
                const result = data.data;
                this.testContent.innerHTML = `
                    <div class="test-result ${result.ready ? 'success' : 'warning'}">
                        <div class="test-header">
                            <i class="fas fa-${result.ready ? 'check-circle' : 'exclamation-triangle'}"></i>
                            <h3>${result.ready ? t('agents.agentReady', 'Agent Ready') : t('agents.agentNotReady', 'Agent Not Ready')}</h3>
                        </div>
                        
                        <div class="test-details">
                            <div class="test-item ${result.tests.command.passed ? 'passed' : 'failed'}">
                                <div class="test-item-header">
                                    <i class="fas fa-${result.tests.command.passed ? 'check' : 'times'}"></i>
                                    <span>${t('agents.commandCheck', 'Command Check')}</span>
                                </div>
                                <p>${this.escapeHtml(result.tests.command.message)}</p>
                            </div>
                            
                            ${result.tests.api_key.required ? `
                            <div class="test-item ${result.tests.api_key.status === 'configured' ? 'passed' : 'failed'}">
                                <div class="test-item-header">
                                    <i class="fas fa-${result.tests.api_key.status === 'configured' ? 'check' : 'times'}"></i>
                                    <span>${t('agents.apiKeyCheck', 'API Key Check')}</span>
                                </div>
                                <p>${this.escapeHtml(result.tests.api_key.message)}</p>
                            </div>
                            ` : ''}
                        </div>

                        <div class="test-summary">
                            <div class="test-summary-row">
                                <span>${t('agents.model', 'Model')}:</span>
                                <code>${this.escapeHtml(result.model)}</code>
                            </div>
                            <div class="test-summary-row">
                                <span>${t('agents.providerUrl', 'Provider')}:</span>
                                <span>${this.escapeHtml(result.provider)}</span>
                            </div>
                            <div class="test-summary-row">
                                <span>${t('agents.executionMode', 'Execution Mode')}:</span>
                                <span>${this.escapeHtml(result.execution_mode)}</span>
                            </div>
                        </div>
                    </div>
                `;
            } else {
                this.testContent.innerHTML = `
                    <div class="test-result error">
                        <div class="test-header">
                            <i class="fas fa-times-circle"></i>
                            <h3>${t('agents.testFailed', 'Test Failed')}</h3>
                        </div>
                        <p>${this.escapeHtml(data.error || 'Unknown error')}</p>
                    </div>
                `;
            }
        } catch (error) {
            this.testContent.innerHTML = `
                <div class="test-result error">
                    <div class="test-header">
                        <i class="fas fa-times-circle"></i>
                            <h3>${t('agents.testFailed', 'Test Failed')}</h3>
                    </div>
                    <p>${this.escapeHtml(error.message)}</p>
                </div>
            `;
        }
    }

    async deleteAgent(agentName) {
        const agent = this.agents.find(a => a.name === agentName);
        if (!agent || !agent.configured) return;

        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm(`Are you sure you want to remove the configuration for '${agentName}'?`, {
                title: t('agents.configureAgent', 'Configure Agent'),
                confirmText: t('common.delete', 'Remove'),
                isDanger: true,
              })
            : confirm(`Are you sure you want to remove the configuration for '${agentName}'?`);
        if (!confirmed) return;

        try {
            const data = await AppState.api.deleteAgent(agentName);

            if (data.success) {
                Notifications.success(data.message);
                await Promise.allSettled([
                    this.loadAgents(),
                    AppState.rolesView?.loadRoles?.(),
                ]);
                document.dispatchEvent(new CustomEvent('agentsChanged', {
                    detail: { action: 'delete', agentName }
                }));
                if (this.currentAgent?.name === agentName) {
                    this.hideDetailPanel();
                }
            } else {
                Notifications.error(data.error || t('agents.failedDelete', 'Failed to delete agent'));
            }
        } catch (error) {
            console.error('Failed to delete agent:', error);
            Notifications.error(error.message || t('agents.failedDelete', 'Failed to delete agent'));
        }
    }

    // ============================================
    // Modal Handlers
    // ============================================

    showAddAgentModal() {
        // Show list of catalog agents that aren't configured
        const unconfigured = this.agents.filter(a => !a.configured);
        
        if (unconfigured.length === 0) {
            Notifications.info(t('agents.allConfigured', 'All available agents are already configured'));
            return;
        }

        this.modalTitle.innerHTML = `<i class="fas fa-plus"></i> ${t('agents.configureAgent', 'Configure Agent')}`;
        
        this.modalForm.innerHTML = `
            <div class="form-group">
                <label for="agent-select">${t('agents.selectAgentLabel', 'Select Agent')}</label>
                <select id="agent-select" class="form-control">
                    ${unconfigured.map(a => `<option value="${a.name}">${a.name}</option>`).join('')}
                </select>
            </div>
            <div class="form-group">
                <label for="agent-cmd">${t('agents.commandOptional', 'Command (optional)')}</label>
                <input type="text" id="agent-cmd" placeholder="${t('agents.leaveDefault', 'Leave empty for default')}">
            </div>
            <div class="form-group">
                <label for="agent-model">${t('agents.modelOptional', 'Model (optional)')}</label>
                <input type="text" id="agent-model" placeholder="${t('agents.leaveDefault', 'Leave empty for default')}">
            </div>
            <div class="form-group">
                <label for="agent-roles">${t('agents.allowedRolesCsv', 'Allowed Roles (comma-separated)')}</label>
                <input type="text" id="agent-roles" placeholder="boss,coder,verifier">
            </div>
        `;

        this.modal.classList.add('active');
    }

    showConfigureAgentModal(agentName) {
        const agent = this.agents.find(a => a.name === agentName);
        if (!agent) return;

        this.modalTitle.innerHTML = `<i class="fas fa-cog"></i> ${t('agents.configure', 'Configure')} ${agent.name}`;
        
        const catalog = agent.catalog || {};
        const selectableModels = catalog.selectable_models || [];

        this.modalForm.innerHTML = `
            <input type="hidden" id="agent-name" value="${agent.name}">
            <div class="form-group">
                <label for="agent-cmd">${t('agents.command', 'Command')}</label>
                <input type="text" id="agent-cmd" value="${catalog.default_cmd || agent.name}" placeholder="Command to run agent">
            </div>
            ${selectableModels.length ? `
            <div class="form-group">
                <label for="agent-model">${t('agents.model', 'Model')}</label>
                <select id="agent-model" class="form-control">
                    ${selectableModels.map(m => `<option value="${m}" ${m === catalog.default_model ? 'selected' : ''}>${m}</option>`).join('')}
                </select>
            </div>
            ` : `
            <div class="form-group">
                <label for="agent-model">${t('agents.model', 'Model')}</label>
                <input type="text" id="agent-model" value="${catalog.default_model || ''}" placeholder="Model name">
            </div>
            `}
            <div class="form-group">
                <label for="agent-roles">${t('agents.allowedRolesCsv', 'Allowed Roles')}</label>
                <div class="checkbox-group">
                    ${['boss', 'coder', 'verifier', 'fallback'].map(role => `
                        <label class="checkbox-label">
                            <input type="checkbox" name="agent-roles" value="${role}" ${catalog.role_capabilities?.includes(role) ? 'checked' : ''}>
                            <span>${role}</span>
                        </label>
                    `).join('')}
                </div>
            </div>
            ${catalog.provider_base_url ? `
            <div class="form-group">
                <label for="agent-base-url">${t('agents.providerUrl', 'Provider Base URL')} (${t('common.none', 'optional')})</label>
                <input type="text" id="agent-base-url" placeholder="${catalog.provider_base_url}">
            </div>
            ` : ''}
        `;

        this.modal.classList.add('active');
    }

    showEditAgentModal(agentName) {
        const agent = this.agents.find(a => a.name === agentName);
        if (!agent || !agent.configured) return;

        this.modalTitle.innerHTML = `<i class="fas fa-edit"></i> ${t('agents.editConfiguration', 'Edit Configuration')} ${agent.name}`;
        
        const catalog = agent.catalog || {};
        const selectableModels = catalog.selectable_models || [];
        const allowedRoles = Array.isArray(agent.allowed_roles) ? agent.allowed_roles : 
                            (agent.allowed_roles || '').split(',').filter(r => r);

        this.modalForm.innerHTML = `
            <input type="hidden" id="agent-name" value="${agent.name}">
            <div class="form-group">
                <label for="agent-cmd">${t('agents.command', 'Command')}</label>
                <input type="text" id="agent-cmd" value="${agent.cmd || ''}" placeholder="Command to run agent">
            </div>
            ${selectableModels.length ? `
            <div class="form-group">
                <label for="agent-model">${t('agents.model', 'Model')}</label>
                <select id="agent-model" class="form-control">
                    ${selectableModels.map(m => `<option value="${m}" ${m === agent.model ? 'selected' : ''}>${m}</option>`).join('')}
                </select>
            </div>
            ` : `
            <div class="form-group">
                <label for="agent-model">${t('agents.model', 'Model')}</label>
                <input type="text" id="agent-model" value="${agent.model || ''}" placeholder="Model name">
            </div>
            `}
            <div class="form-group">
                <label for="agent-roles">${t('agents.allowedRolesCsv', 'Allowed Roles')}</label>
                <div class="checkbox-group">
                    ${['boss', 'coder', 'verifier', 'fallback'].map(role => `
                        <label class="checkbox-label">
                            <input type="checkbox" name="agent-roles" value="${role}" ${allowedRoles.includes(role) ? 'checked' : ''}>
                            <span>${role}</span>
                        </label>
                    `).join('')}
                </div>
            </div>
            ${catalog.provider_base_url || agent.provider_base_url ? `
            <div class="form-group">
                <label for="agent-base-url">${t('agents.providerUrl', 'Provider Base URL')}</label>
                <input type="text" id="agent-base-url" value="${agent.provider_base_url || ''}" placeholder="${catalog.provider_base_url || 'https://api.example.com'}">
            </div>
            ` : ''}
            ${catalog.provider_env_key ? `
            <div class="form-info">
                <i class="fas fa-info-circle"></i>
                <span>Requires ${catalog.provider_env_key} environment variable</span>
            </div>
            ` : ''}
        `;

        this.modal.classList.add('active');
    }

    hideModal() {
        this.modal?.classList.remove('active');
    }

    showTestModal() {
        this.testModal?.classList.add('active');
    }

    hideTestModal() {
        this.testModal?.classList.remove('active');
    }

    async handleSaveAgent() {
        const agentNameInput = document.getElementById('agent-name');
        const agentSelect = document.getElementById('agent-select');
        
        const name = agentNameInput?.value || agentSelect?.value;
        if (!name) {
            Notifications.warning(t('agents.pleaseSelectAgent', 'Please select an agent'));
            return;
        }

        const cmdInput = document.getElementById('agent-cmd');
        const modelInput = document.getElementById('agent-model');
        const baseUrlInput = document.getElementById('agent-base-url');

        const body = { name };

        if (cmdInput?.value) body.cmd = cmdInput.value;
        if (modelInput?.value) body.model = modelInput.value;
        if (baseUrlInput?.value) body.provider_base_url = baseUrlInput.value;

        // Get selected roles from checkboxes
        const roleCheckboxes = document.querySelectorAll('input[name="agent-roles"]:checked');
        if (roleCheckboxes.length > 0) {
            body.allowedRoles = Array.from(roleCheckboxes).map(cb => cb.value);
        }

        // Disable button during submission
        if (this.modalConfirm) {
            this.modalConfirm.disabled = true;
            this.modalConfirm.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> ${t('agents.saving', 'Saving...')}`;
        }

        try {
            const data = await AppState.api.saveAgent(body);

            if (data.success) {
                Notifications.success(data.message);
                this.hideModal();
                await this.loadAgents();
            } else {
                Notifications.error(data.error || t('agents.failedSave', 'Failed to save agent'));
            }
        } catch (error) {
            console.error('Failed to save agent:', error);
            Notifications.error(error.message || t('agents.failedSave', 'Failed to save agent'));
        } finally {
            // Re-enable button
            if (this.modalConfirm) {
                this.modalConfirm.disabled = false;
                this.modalConfirm.innerHTML = `<i class="fas fa-save"></i> ${t('agents.save', 'Save')}`;
            }
        }
    }

    // ============================================
    // Search & Filter Handlers
    // ============================================

    handleSearch(value) {
        this.renderAgentsList(value, this.filterSelect?.value || 'all');
    }

    handleFilter() {
        this.renderAgentsList(this.searchInput?.value || '', this.filterSelect?.value || 'all');
    }

    // ============================================
    // Utilities
    // ============================================

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
}

// Global instance for access from inline handlers
let AgentsViewInstance = null;
