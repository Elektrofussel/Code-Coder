/**
 * Code-Coder WebUI - Roles Management View
 * Role assignment and agent allocation interface
 */

// ============================================
// Roles View Class
// ============================================
class RolesView {
    constructor() {
        this.roles = [];
        this.assignments = {};
        this.agents = [];
        this.refreshInterval = null;
        this.init();
    }

    init() {
        this.bindElements();
        this.bindEvents();
    }

    bindElements() {
        // Main elements
        this.container = document.getElementById('roles-container');
        this.grid = document.getElementById('roles-grid');

        // Role assignment modal
        this.modal = document.getElementById('role-assign-modal');
        this.modalTitle = document.getElementById('role-modal-title');
        this.modalContent = document.getElementById('role-modal-content');
        this.modalClose = document.getElementById('role-modal-close');
        this.modalCancel = document.getElementById('role-modal-cancel');
        this.modalConfirm = document.getElementById('role-modal-confirm');

        // Validation modal
        this.validationModal = document.getElementById('role-validation-modal');
        this.validationContent = document.getElementById('role-validation-content');
        this.validationClose = document.getElementById('role-validation-close');
    }

    bindEvents() {
        // Modal events
        this.modalClose?.addEventListener('click', () => this.hideModal());
        this.modalCancel?.addEventListener('click', () => this.hideModal());
        this.modalConfirm?.addEventListener('click', () => this.handleSaveAssignment());

        // Validation modal events
        this.validationClose?.addEventListener('click', () => this.hideValidationModal());

        // Close modals on overlay click
        this.modal?.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideModal());
        this.validationModal?.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideValidationModal());
    }

    // ============================================
    // Data Loading
    // ============================================

    async loadRoles() {
        try {
            const [rolesResponse, agentsResponse] = await Promise.all([
                AppState.api.getRoles(),
                AppState.api.getAgents(),
            ]);

            if (rolesResponse.success) {
                this.roles = rolesResponse.data.roles;
                this.assignments = rolesResponse.data.assignments;
            }
            if (agentsResponse.success) {
                this.agents = agentsResponse.data.agents.filter(a => a.configured);
            }

            this.renderRolesList();
        } catch (error) {
            console.error('Failed to load roles:', error);
            this.showError(`Failed to load roles: ${error.message || 'Please try again.'}`);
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
            if (AppState.currentView === 'roles') {
                this.loadRoles();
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

    renderRolesList() {
        if (!this.grid) return;

        if (this.roles.length === 0) {
            this.renderEmptyState();
            return;
        }

        this.grid.innerHTML = this.roles.map(role => this.createRoleCard(role)).join('');
        
        // Bind card events
        this.bindCardEvents();
    }

    createRoleCard(role) {
        const assignedAgent = this.agents.find(a => a.name === role.assigned_agent);
        const status = assignedAgent?.status || {};
        
        const hasAssignment = !!role.assigned_agent;
        const isReady = hasAssignment && status.ready;

        return `
            <div class="role-card ${isReady ? 'ready' : hasAssignment ? 'warning' : 'unassigned'}" data-role-name="${role.name}">
                <div class="role-card-header">
                    <div class="role-icon">
                        <i class="fas fa-${this.getRoleIcon(role.name)}"></i>
                    </div>
                    <div class="role-info">
                        <h3 class="role-name">${role.label}</h3>
                        <span class="role-status ${isReady ? 'ready' : hasAssignment ? 'warning' : 'unassigned'}">
                            ${isReady ? t('roles.ready', 'Ready') : hasAssignment ? t('roles.notReady', 'Not Ready') : t('roles.unassigned', 'Unassigned')}
                        </span>
                    </div>
                </div>
                <div class="role-card-body">
                    <p class="role-description">${this.escapeHtml(role.description)}</p>
                    
                    <div class="role-assignment">
                        <label>${t('roles.assignedAgent', 'Assigned Agent')}</label>
                        <div class="assignment-display">
                            ${hasAssignment ? `
                                <div class="assigned-agent">
                                    <i class="fas fa-robot"></i>
                                    <span>${this.escapeHtml(role.assigned_agent)}</span>
                                    ${assignedAgent ? `
                                        <span class="agent-status-badge ${status.ready ? 'ready' : 'not-ready'}">
                                            ${status.ready ? t('roles.ready', 'Ready') : t('roles.notReady', 'Not Ready')}
                                        </span>
                                    ` : ''}
                                </div>
                            ` : `
                                <div class="no-assignment">
                                    <i class="fas fa-minus-circle"></i>
                                    <span>${t('roles.noAgentAssigned', 'No agent assigned')}</span>
                                </div>
                            `}
                        </div>
                    </div>

                    <div class="role-requirements">
                        <label>${t('roles.requiredCapability', 'Required Capability')}</label>
                        <span class="capability-tag">${this.formatCapability(role.required_capability)}</span>
                    </div>

                    <div class="role-available-agents">
                        <label>${t('roles.availableAgents', 'Available Agents')} (${role.available_agents.length})</label>
                        <div class="agent-chips">
                            ${role.available_agents.slice(0, 5).map(agent => `
                                <span class="agent-chip ${agent.name === role.assigned_agent ? 'active' : ''} ${!agent.configured ? 'not-configured' : ''}">
                                    ${this.escapeHtml(agent.name)}
                                </span>
                            `).join('')}
                            ${role.available_agents.length > 5 ? `
                                <span class="agent-chip more">+${t('roles.more', '{n} more', { n: role.available_agents.length - 5 })}</span>
                            ` : ''}
                        </div>
                    </div>
                </div>
                <div class="role-card-footer">
                    <button class="btn btn-primary btn-assign" data-role-name="${role.name}">
                        <i class="fas fa-user-plus"></i> ${hasAssignment ? t('roles.changeAgent', 'Change Agent') : t('roles.assignAgent', 'Assign Agent')}
                    </button>
                    ${hasAssignment ? `
                        <button class="btn btn-secondary btn-unassign" data-role-name="${role.name}">
                            <i class="fas fa-times"></i>
                        </button>
                    ` : ''}
                </div>
            </div>
        `;
    }

    renderEmptyState() {
        if (!this.grid) return;

        this.grid.innerHTML = `
            <div class="empty-state" style="grid-column: 1 / -1;">
                <i class="fas fa-user-slash"></i>
                <p>${t('roles.noRolesFound', 'No roles found')}</p>
                <p class="subtitle">${t('roles.corrupted', 'Role configuration may be corrupted')}</p>
            </div>
        `;
    }

    showError(message) {
        if (!this.grid) return;
        this.grid.innerHTML = `
            <div class="empty-state" style="grid-column: 1 / -1;">
                <i class="fas fa-exclamation-circle"></i>
                <p>${this.escapeHtml(message)}</p>
                <button class="btn btn-secondary" onclick="RolesViewInstance.loadRoles()">
                    <i class="fas fa-redo"></i> ${t('roles.retry', 'Retry')}
                </button>
            </div>
        `;
    }

    bindCardEvents() {
        // Assign buttons
        this.grid?.querySelectorAll('.btn-assign').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const roleName = e.currentTarget.dataset.roleName;
                this.showAssignModal(roleName);
            });
        });

        // Unassign buttons
        this.grid?.querySelectorAll('.btn-unassign').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const roleName = e.currentTarget.dataset.roleName;
                this.unassignAgent(roleName);
            });
        });
    }

    // ============================================
    // Modal Handlers
    // ============================================

    showAssignModal(roleName) {
        const role = this.roles.find(r => r.name === roleName);
        if (!role) return;

        this.currentRole = role;
        this.modalTitle.innerHTML = `<i class="fas fa-user-plus"></i> ${t('roles.assignTo', 'Assign Agent to {role}', { role: role.label })}`;

        this.modalContent.innerHTML = `
            <div class="role-assign-info">
                <p><strong>${t('roles.roleLabel', 'Role')}:</strong> ${role.label}</p>
                <p><strong>${t('roles.description', 'Description')}:</strong> ${this.escapeHtml(role.description)}</p>
                <p><strong>${t('roles.requiredCapability', 'Required Capability')}:</strong> ${this.formatCapability(role.required_capability)}</p>
            </div>

            <div class="form-group">
                <label for="agent-select">${t('roles.selectAgent', 'Select Agent')}</label>
                <select id="agent-select" class="form-control" size="8">
                    <option value="">${t('roles.unassignedOption', '-- Unassigned --')}</option>
                    ${role.available_agents.map(agent => {
                        const isCurrent = agent.name === role.assigned_agent;
                        const status = agent.configured ? 
                            (agent.can_orchestrate || agent.can_generate_code || agent.can_review_code ? '✓ ' : '') : 
                            '⚠ Not configured';
                        return `<option value="${agent.name}" ${isCurrent ? 'selected' : ''}>
                            ${this.escapeHtml(agent.name)} ${status}
                        </option>`;
                    }).join('')}
                </select>
            </div>

            ${role.available_agents.length === 0 ? `
                <div class="alert alert-warning">
                    <i class="fas fa-exclamation-triangle"></i>
                    <span>${t('roles.noAgentsForRole', 'No agents available for this role. Configure agents first.')}</span>
                </div>
            ` : ''}

            <div class="agent-capabilities-hint">
                <small>
                    <i class="fas fa-info-circle"></i>
                    ${t('roles.capabilityHint', 'Only agents with the required capability can be assigned.')}
                </small>
            </div>
        `;

        this.modal.classList.add('active');
    }

    hideModal() {
        this.modal?.classList.remove('active');
        this.currentRole = null;
    }

    showValidationModal(validationResult) {
        this.validationContent.innerHTML = `
            <div class="validation-result">
                <div class="validation-header">
                    <i class="fas fa-exclamation-triangle"></i>
                    <h3>${t('roles.configurationWarning', 'Configuration Warning')}</h3>
                </div>
                <p>${this.escapeHtml(validationResult.message)}</p>
                
                <div class="validation-suggestions">
                    <h4>${t('roles.suggestions', 'Suggestions:')}</h4>
                    <ul>
                        ${validationResult.suggestions.map(s => `<li>${this.escapeHtml(s)}</li>`).join('')}
                    </ul>
                </div>
            </div>
        `;
        this.validationModal.classList.add('active');
    }

    hideValidationModal() {
        this.validationModal?.classList.remove('active');
    }

    async handleSaveAssignment() {
        if (!this.currentRole) return;

        const agentSelect = document.getElementById('agent-select');
        const agentName = agentSelect?.value || '';

        // Disable button during submission
        if (this.modalConfirm) {
            this.modalConfirm.disabled = true;
            this.modalConfirm.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> ${t('roles.saving', 'Saving...')}`;
        }

        try {
            const data = await AppState.api.assignRole(this.currentRole.name, agentName);

            if (data.success) {
                Notifications.success(data.message);
                this.hideModal();
                await this.loadRoles();
            } else {
                Notifications.error(data.error || t('roles.failedAssign', 'Failed to assign agent'));
            }
        } catch (error) {
            console.error('Failed to save assignment:', error);
            Notifications.error(error.message || t('roles.failedSave', 'Failed to save assignment'));
        } finally {
            // Re-enable button
            if (this.modalConfirm) {
                this.modalConfirm.disabled = false;
                this.modalConfirm.innerHTML = `<i class="fas fa-save"></i> ${t('roles.saveAssignment', 'Save Assignment')}`;
            }
        }
    }

    async unassignAgent(roleName) {
        const role = this.roles.find(r => r.name === roleName);
        if (!role || !role.assigned_agent) return;

        const confirmed = ConfirmDialog
            ? await ConfirmDialog.confirm(`Are you sure you want to unassign '${role.assigned_agent}' from the ${role.label} role?`, {
                title: t('roles.unassignAgent', 'Unassign Agent'),
                confirmText: t('roles.unassigned', 'Unassign'),
                isDanger: false,
              })
            : confirm(`Are you sure you want to unassign '${role.assigned_agent}' from the ${role.label} role?`);
        if (!confirmed) return;

        try {
            const data = await AppState.api.assignRole(roleName, '');

            if (data.success) {
                Notifications.success(t('roles.unassignedSuccess', 'Agent unassigned from {role} role', { role: role.label }));
                await this.loadRoles();
            } else {
                Notifications.error(data.error || t('roles.failedUnassign', 'Failed to unassign agent'));
            }
        } catch (error) {
            console.error('Failed to unassign agent:', error);
            Notifications.error(error.message || t('roles.failedUnassign', 'Failed to unassign agent'));
        }
    }

    // ============================================
    // Validation & Recommendations
    // ============================================

    validateConfiguration() {
        const issues = [];
        const warnings = [];

        // Check if all roles are assigned
        const unassignedRoles = this.roles.filter(r => !r.assigned_agent);
        if (unassignedRoles.length > 0) {
            issues.push({
                type: 'warning',
                message: t('roles.unassignedRoles', 'Unassigned roles: {roles}', { roles: unassignedRoles.map(r => r.label).join(', ') }),
                suggestion: t('roles.assignAllHint', 'Assign agents to all roles for optimal performance.')
            });
        }

        // Check if assigned agents are ready
        this.roles.forEach(role => {
            if (role.assigned_agent) {
                const agent = this.agents.find(a => a.name === role.assigned_agent);
                if (!agent) {
                    issues.push({
                        type: 'error',
                        message: t('roles.agentNotConfigured', "Agent '{agent}' assigned to {role} is not configured", { agent: role.assigned_agent, role: role.label }),
                        suggestion: t('roles.configureAgentHint', 'Configure the agent or assign a different one.')
                    });
                } else if (!agent.status?.ready) {
                    warnings.push({
                        type: 'warning',
                        message: t('roles.agentNotReady', "Agent '{agent}' for {role} is not ready", { agent: role.assigned_agent, role: role.label }),
                        suggestion: t('roles.checkAgentHint', 'Check agent configuration and test the connection.')
                    });
                }
            }
        });

        return { issues, warnings };
    }

    showValidationSummary() {
        const { issues, warnings } = this.validateConfiguration();
        
        if (issues.length === 0 && warnings.length === 0) {
            Notifications.success(t('roles.configLooksGood', 'Role configuration looks good!'));
            return;
        }

        const content = [
            ...issues.map(i => `<div class="validation-item error"><i class="fas fa-times-circle"></i> ${this.escapeHtml(i.message)}<p>${this.escapeHtml(i.suggestion)}</p></div>`),
            ...warnings.map(w => `<div class="validation-item warning"><i class="fas fa-exclamation-triangle"></i> ${this.escapeHtml(w.message)}<p>${this.escapeHtml(w.suggestion)}</p></div>`)
        ].join('');

        this.validationContent.innerHTML = `
            <div class="validation-summary">
                <div class="validation-header">
                    <h3>${t('roles.configurationCheck', 'Configuration Check')}</h3>
                </div>
                ${content}
            </div>
        `;
        this.validationModal.classList.add('active');
    }

    // ============================================
    // Utilities
    // ============================================

    getRoleIcon(roleName) {
        const icons = {
            'boss': 'crown',
            'coder': 'code',
            'verifier': 'check-double',
        };
        return icons[roleName] || 'user';
    }

    formatCapability(capability) {
        const formats = {
            'can_orchestrate': 'Orchestration',
            'can_generate_code': 'Code Generation',
            'can_review_code': 'Code Review',
        };
        return formats[capability] || capability.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
    }

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
}

// Global instance for access from inline handlers
let RolesViewInstance = null;
