/**
 * Code-Coder WebUI - Projects View
 * Multi-project support management interface
 */

// ============================================
// Projects View Class
// ============================================
class ProjectsView {
    constructor() {
        this.projects = [];
        this.activeProjectId = null;
        this.refreshInterval = null;
        this.deleteProjectId = null;
        this.init();
    }

    init() {
        this.bindElements();
        this.bindEvents();
    }

    bindElements() {
        // Main elements
        this.grid = document.getElementById('projects-grid');
        this.searchInput = document.getElementById('projects-search');
        this.addButton = document.getElementById('btn-add-project');
        this.activeIndicator = document.getElementById('active-project-indicator');

        // Add project modal elements
        this.addModal = document.getElementById('add-project-modal');
        this.nameInput = document.getElementById('project-name');
        this.pathInput = document.getElementById('project-path');
        this.descriptionInput = document.getElementById('project-description');
        this.modalClose = document.getElementById('modal-close');
        this.modalCancel = document.getElementById('modal-cancel');
        this.modalConfirm = document.getElementById('modal-confirm');

        // Delete modal elements
        this.deleteModal = document.getElementById('delete-project-modal');
        this.deleteProjectName = document.getElementById('delete-project-name');
        this.deleteModalClose = document.getElementById('delete-modal-close');
        this.deleteModalCancel = document.getElementById('delete-modal-cancel');
        this.deleteModalConfirm = document.getElementById('delete-modal-confirm');
    }

    bindEvents() {
        // Add project button
        this.addButton?.addEventListener('click', () => this.showAddProjectModal());

        // Modal events - Add
        this.modalClose?.addEventListener('click', () => this.hideAddProjectModal());
        this.modalCancel?.addEventListener('click', () => this.hideAddProjectModal());
        this.modalConfirm?.addEventListener('click', () => this.handleAddProject());

        // Modal events - Delete
        this.deleteModalClose?.addEventListener('click', () => this.hideDeleteModal());
        this.deleteModalCancel?.addEventListener('click', () => this.hideDeleteModal());
        this.deleteModalConfirm?.addEventListener('click', () => this.handleDeleteConfirm());

        // Search
        this.searchInput?.addEventListener('input', (e) => this.handleSearch(e.target.value));

        // Close modals on overlay click
        this.addModal?.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideAddProjectModal());
        this.deleteModal?.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideDeleteModal());

        // Enter key in modal inputs
        this.nameInput?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') this.handleAddProject();
        });
        this.pathInput?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') this.handleAddProject();
        });
    }

    // ============================================
    // Data Loading
    // ============================================

    async loadProjects() {
        try {
            const result = await AppState.api.getProjects();
            this.projects = result?.data?.projects || result?.projects || (Array.isArray(result) ? result : []);
            const activeProject = await AppState.api.getActiveProject().catch(() => null);
            this.activeProjectId = activeProject?.data?.id || activeProject?.id || null;
            
            // Update AppState
            AppState.currentProject = this.activeProjectId;
            AppState.projects = this.projects;
            
            this.renderProjectList();
            this.updateActiveIndicator();
            this.updateHeaderProjectName();
        } catch (error) {
            console.error('Failed to load projects:', error);
            this.showError('Failed to load projects. Please try again.');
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
            if (AppState.currentView === 'projects') {
                this.loadProjects();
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

    renderProjectList(filterText = '') {
        if (!this.grid) return;

        const filteredProjects = this.filterProjects(this.projects, filterText);

        if (filteredProjects.length === 0) {
            this.renderEmptyState(filterText);
            return;
        }

        this.grid.innerHTML = filteredProjects.map(project => this.createProjectCard(project)).join('');
        
        // Bind card button events
        this.bindCardEvents();
    }

    filterProjects(projects, filterText) {
        if (!filterText.trim()) return projects;
        
        const search = filterText.toLowerCase();
        return projects.filter(project => 
            project.name?.toLowerCase().includes(search) ||
            project.path?.toLowerCase().includes(search) ||
            project.description?.toLowerCase().includes(search)
        );
    }

    createProjectCard(project) {
        const isActive = project.id === this.activeProjectId;
        const lastAccessed = this.formatDate(project.last_accessed || project.updated_at);
        
        return `
            <div class="project-card ${isActive ? 'active' : ''}" data-project-id="${project.id}">
                <div class="project-card-header">
                    <div class="project-icon">
                        <i class="fas fa-folder${isActive ? '-open' : ''}"></i>
                    </div>
                    <div class="project-info">
                        <h3 class="project-name">${this.escapeHtml(project.name)}</h3>
                        ${isActive ? `<span class="project-badge active"><i class="fas fa-check"></i> ${t('projects.active', 'Active')}</span>` : ''}
                    </div>
                </div>
                <div class="project-card-body">
                    <div class="project-path" title="${this.escapeHtml(project.path)}">
                        <i class="fas fa-map-marker-alt"></i>
                        <span>${this.escapeHtml(this.truncatePath(project.path, 35))}</span>
                    </div>
                    ${project.description ? `
                        <div class="project-description">
                            ${this.escapeHtml(project.description)}
                        </div>
                    ` : ''}
                    <div class="project-meta">
                        <span class="project-last-accessed">
                            <i class="fas fa-clock"></i>
                            ${lastAccessed}
                        </span>
                    </div>
                </div>
                <div class="project-card-footer">
                    <button class="btn btn-primary btn-switch" data-project-id="${project.id}" ${isActive ? 'disabled' : ''}>
                        <i class="fas fa-exchange-alt"></i>
                        ${isActive ? t('projects.active', 'Active') : t('projects.switch', 'Switch')}
                    </button>
                    <button class="btn btn-secondary btn-delete" data-project-id="${project.id}" data-project-name="${this.escapeHtml(project.name)}">
                        <i class="fas fa-trash"></i>
                    </button>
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
                    <p>${t('projects.noAgentsMatch', 'No projects match')} "${this.escapeHtml(filterText)}"</p>
                    <button class="btn btn-secondary" onclick="document.getElementById('projects-search').value=''; document.getElementById('projects-search').dispatchEvent(new Event('input'))">
                        ${t('agents.clearFilter', 'Clear Search')}
                    </button>
                </div>
            `;
        } else {
            this.grid.innerHTML = `
                <div class="empty-state" style="grid-column: 1 / -1;">
                    <i class="fas fa-folder-open"></i>
                    <p>${t('projects.emptyTitle', 'No projects yet')}</p>
                    <p class="subtitle">${t('projects.emptyBody', 'Add your first project to get started')}</p>
                    <button class="btn btn-primary" onclick="ProjectsViewInstance.showAddProjectModal()">
                        <i class="fas fa-plus"></i> ${t('projects.addProject', 'Add Project')}
                    </button>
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
                <button class="btn btn-secondary" onclick="ProjectsViewInstance.loadProjects()">
                    <i class="fas fa-redo"></i> ${t('projects.retry', 'Retry')}
                </button>
            </div>
        `;
    }

    bindCardEvents() {
        // Switch buttons
        this.grid?.querySelectorAll('.btn-switch').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const projectId = e.currentTarget.dataset.projectId;
                this.switchProject(projectId);
            });
        });

        // Delete buttons
        this.grid?.querySelectorAll('.btn-delete').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const projectId = e.currentTarget.dataset.projectId;
                const projectName = e.currentTarget.dataset.projectName;
                this.showDeleteModal(projectId, projectName);
            });
        });
    }

    updateActiveIndicator() {
        if (!this.activeIndicator) return;

        const activeProject = this.projects.find(p => p.id === this.activeProjectId);
        
        if (activeProject) {
            this.activeIndicator.innerHTML = `
                <i class="fas fa-check-circle"></i>
                <span>${t('projects.active', 'Active')}: <strong>${this.escapeHtml(activeProject.name)}</strong></span>
            `;
            this.activeIndicator.classList.add('has-active');
        } else {
            this.activeIndicator.innerHTML = `
                <i class="fas fa-info-circle"></i>
                <span>${t('projects.noActiveProject', 'No active project')}</span>
            `;
            this.activeIndicator.classList.remove('has-active');
        }
    }

    updateHeaderProjectName() {
        // Update header with active project name if on workspace view
        const breadcrumb = document.getElementById('breadcrumb');
        if (!breadcrumb || AppState.currentView !== 'workspace') return;

        const activeProject = this.projects.find(p => p.id === this.activeProjectId);
        if (activeProject) {
            breadcrumb.innerHTML = `<span>${t('nav.workspace', 'Workspace')}</span> <span class="breadcrumb-separator">/</span> <span class="breadcrumb-project">${this.escapeHtml(activeProject.name)}</span>`;
        }
    }

    // ============================================
    // Actions
    // ============================================

    async switchProject(projectId) {
        try {
            const project = this.projects.find(p => p.id === projectId);
            if (!project) return;

            // Show loading state on the button
            const btn = this.grid?.querySelector(`.btn-switch[data-project-id="${projectId}"]`);
            if (btn) {
                btn.disabled = true;
                btn.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> ${t('projects.switching', 'Switching...')}`;
            }

            await AppState.api.setActiveProject(projectId);
            this.activeProjectId = projectId;
            AppState.currentProject = projectId;

            // Emit project changed event
            document.dispatchEvent(new CustomEvent('projectChanged', {
                detail: { projectId, project }
            }));

            Notifications.success(t('projects.switchedTo', 'Switched to project: {name}', { name: project.name }));
            
            // Re-render to update UI
            this.renderProjectList(this.searchInput?.value || '');
            this.updateActiveIndicator();
            this.updateHeaderProjectName();
        } catch (error) {
            console.error('Failed to switch project:', error);
            Notifications.error(t('projects.failedSwitch', 'Failed to switch project'));
            this.renderProjectList(this.searchInput?.value || '');
        }
    }

    async addProject(name, path, description = '') {
        try {
            const result = await AppState.api.createProject(name, description, path);
            Notifications.success(t('projects.addedSuccess', 'Project "{name}" added successfully', { name }));
            await this.loadProjects();
            document.dispatchEvent(new CustomEvent('projectsChanged', {
                detail: { action: 'create', project: result.data || null }
            }));
            return true;
        } catch (error) {
            console.error('Failed to add project:', error);
            Notifications.error(error.message || t('projects.failedAdd', 'Failed to add project'));
            return false;
        }
    }

    async deleteProject(projectId) {
        try {
            const deletedProject = this.projects.find(p => p.id === projectId) || null;
            await AppState.api.deleteProject(projectId);
            
            // If we deleted the active project, clear it
            if (projectId === this.activeProjectId) {
                this.activeProjectId = null;
                AppState.currentProject = null;
                document.dispatchEvent(new CustomEvent('projectChanged', {
                    detail: { projectId: null, project: null }
                }));
            }

            Notifications.success(t('projects.deletedSuccess', 'Project deleted successfully'));
            await this.loadProjects();
            if (deletedProject) {
                document.dispatchEvent(new CustomEvent('projectsChanged', {
                    detail: { action: 'delete', projectId, project: deletedProject }
                }));
            }
            return true;
        } catch (error) {
            console.error('Failed to delete project:', error);
            Notifications.error(error.message || t('projects.failedDelete', 'Failed to delete project'));
            return false;
        }
    }

    // ============================================
    // Modal Handlers
    // ============================================

    showAddProjectModal() {
        if (!this.addModal) return;
        
        // Clear inputs
        this.nameInput.value = '';
        this.pathInput.value = '';
        this.descriptionInput.value = '';
        
        this.addModal.classList.add('active');
        this.nameInput?.focus();
    }

    hideAddProjectModal() {
        this.addModal?.classList.remove('active');
    }

    async handleAddProject() {
        const name = this.nameInput?.value.trim();
        const path = this.pathInput?.value.trim();
        const description = this.descriptionInput?.value.trim();

        if (!name) {
            Notifications.warning(t('projects.enterName', 'Please enter a project name'));
            this.nameInput?.focus();
            return;
        }

        if (!path) {
            Notifications.warning(t('projects.enterPath', 'Please enter a project path'));
            this.pathInput?.focus();
            return;
        }

        // Disable button during submission
        if (this.modalConfirm) {
            this.modalConfirm.disabled = true;
            this.modalConfirm.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> ${t('projects.adding', 'Adding...')}`;
        }

        const success = await this.addProject(name, path, description);
        
        // Re-enable button
        if (this.modalConfirm) {
            this.modalConfirm.disabled = false;
            this.modalConfirm.innerHTML = `<i class="fas fa-plus"></i> ${t('projects.addProject', 'Add Project')}`;
        }

        if (success) {
            this.hideAddProjectModal();
        }
    }

    showDeleteModal(projectId, projectName) {
        if (!this.deleteModal) return;
        
        this.deleteProjectId = projectId;
        if (this.deleteProjectName) {
            this.deleteProjectName.textContent = projectName;
        }
        
        this.deleteModal.classList.add('active');
    }

    hideDeleteModal() {
        this.deleteModal?.classList.remove('active');
        this.deleteProjectId = null;
    }

    async handleDeleteConfirm() {
        if (!this.deleteProjectId) return;

        // Disable button during deletion
        if (this.deleteModalConfirm) {
            this.deleteModalConfirm.disabled = true;
            this.deleteModalConfirm.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> ${t('projects.deleting', 'Deleting...')}`;
        }

        await this.deleteProject(this.deleteProjectId);

        // Re-enable button
        if (this.deleteModalConfirm) {
            this.deleteModalConfirm.disabled = false;
            this.deleteModalConfirm.innerHTML = `<i class="fas fa-trash"></i> ${t('common.delete', 'Delete')}`;
        }

        this.hideDeleteModal();
    }

    // ============================================
    // Search Handler
    // ============================================

    handleSearch(value) {
        this.renderProjectList(value);
    }

    // ============================================
    // Git Clone Support
    // ============================================
    
    showCloneProjectModal() {
        // Create Clone-Modal if not exists
        if (!this.cloneModal) {
            this.createCloneModal();
        }
        
        this.cloneModal.classList.add('active');
        this.cloneNameInput?.focus();
    }
    
    hideCloneProjectModal() {
        this.cloneModal?.classList.remove('active');
        if (this.cloneAuthTypeInput) {
            this.cloneAuthTypeInput.value = '';
            this.updateCloneAuthFields();
        }
        [this.cloneAuthTokenInput, this.cloneAuthUsernameInput, this.cloneAuthPasswordInput, this.cloneAuthSshKeyInput].forEach((input) => {
            if (input) input.value = '';
        });
    }
    
    createCloneModal() {
        this.cloneModal = document.createElement('div');
        this.cloneModal.className = 'modal';
        this.cloneModal.innerHTML = `
            <div class="modal-overlay"></div>
            <div class="modal-content">
                <div class="modal-header">
                    <h3><i class="fab fa-git-alt"></i> ${t('projects.clone.title', 'Clone Repository')}</h3>
                    <button class="modal-close" id="clone-modal-close"><i class="fas fa-times"></i></button>
                </div>
                <div class="modal-body">
                    <div class="form-group">
                        <label>${t('projects.clone.projectName', 'Project Name')}</label>
                        <input type="text" id="clone-project-name" placeholder="my-project">
                    </div>
                    <div class="form-group">
                        <label>${t('projects.clone.repositoryUrl', 'Repository URL')}</label>
                        <input type="text" id="clone-repo-url" placeholder="https://github.com/user/repo.git">
                        <small>${t('projects.clone.supports', 'Supports GitHub, Gitea, GitLab, and other git repositories')}</small>
                    </div>
                    <div class="form-group">
                        <label>${t('projects.clone.localPath', 'Local Path')}</label>
                        <input type="text" id="clone-local-path" placeholder="/home/user/projects/my-project">
                    </div>
                    <div class="form-group">
                        <label>${t('projects.clone.authentication', 'Authentication')}</label>
                        <select id="clone-auth-type">
                            <option value="">${t('projects.clone.publicRepo', 'None / Public Repository')}</option>
                            <option value="token">${t('projects.clone.httpsToken', 'HTTPS Token')}</option>
                            <option value="basic">${t('projects.clone.httpsBasic', 'HTTPS Username + Password')}</option>
                            <option value="ssh">${t('projects.clone.sshKey', 'SSH Private Key')}</option>
                        </select>
                    </div>
                    <div class="form-group" id="clone-auth-token-group" hidden>
                        <label>${t('projects.clone.accessToken', 'Access Token')}</label>
                        <input type="password" id="clone-auth-token" placeholder="ghp_xxx or similar">
                    </div>
                    <div class="form-group" id="clone-auth-username-group" hidden>
                        <label>${t('projects.clone.username', 'Username')}</label>
                        <input type="text" id="clone-auth-username" placeholder="git username">
                    </div>
                    <div class="form-group" id="clone-auth-password-group" hidden>
                        <label>${t('projects.clone.password', 'Password / Personal Access Token')}</label>
                        <input type="password" id="clone-auth-password" placeholder="password or personal access token">
                    </div>
                    <div class="form-group" id="clone-auth-ssh-group" hidden>
                        <label>${t('projects.clone.sshKeyPath', 'SSH Private Key Path')}</label>
                        <input type="text" id="clone-auth-ssh-key" placeholder="/root/.ssh/id_ed25519">
                    </div>
                </div>
                <div class="modal-footer">
                    <button class="btn btn-secondary" id="clone-modal-cancel">${t('common.cancel', 'Cancel')}</button>
                    <button class="btn btn-primary" id="clone-modal-confirm"><i class="fab fa-git-alt"></i> ${t('common.confirm', 'Clone')}</button>
                </div>
            </div>
        `;
        document.body.appendChild(this.cloneModal);
        
        // Bind elements
        this.cloneNameInput = document.getElementById('clone-project-name');
        this.cloneUrlInput = document.getElementById('clone-repo-url');
        this.clonePathInput = document.getElementById('clone-local-path');
        this.cloneAuthTypeInput = document.getElementById('clone-auth-type');
        this.cloneAuthTokenInput = document.getElementById('clone-auth-token');
        this.cloneAuthUsernameInput = document.getElementById('clone-auth-username');
        this.cloneAuthPasswordInput = document.getElementById('clone-auth-password');
        this.cloneAuthSshKeyInput = document.getElementById('clone-auth-ssh-key');
        this.cloneModalClose = document.getElementById('clone-modal-close');
        this.cloneModalCancel = document.getElementById('clone-modal-cancel');
        this.cloneModalConfirm = document.getElementById('clone-modal-confirm');
        
        // Bind events
        this.cloneModalClose?.addEventListener('click', () => this.hideCloneProjectModal());
        this.cloneModalCancel?.addEventListener('click', () => this.hideCloneProjectModal());
        this.cloneModalConfirm?.addEventListener('click', () => this.handleCloneProject());
        this.cloneModal.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideCloneProjectModal());
        this.cloneAuthTypeInput?.addEventListener('change', () => this.updateCloneAuthFields());
        this.updateCloneAuthFields();
    }

    updateCloneAuthFields() {
        const authType = this.cloneAuthTypeInput?.value || '';
        document.getElementById('clone-auth-token-group')?.toggleAttribute('hidden', authType !== 'token');
        document.getElementById('clone-auth-username-group')?.toggleAttribute('hidden', authType !== 'basic');
        document.getElementById('clone-auth-password-group')?.toggleAttribute('hidden', authType !== 'basic');
        document.getElementById('clone-auth-ssh-group')?.toggleAttribute('hidden', authType !== 'ssh');
    }
    
    async handleCloneProject() {
        const name = this.cloneNameInput?.value.trim();
        const url = this.cloneUrlInput?.value.trim();
        const path = this.clonePathInput?.value.trim();
        const authType = this.cloneAuthTypeInput?.value || '';
        
        if (!name) {
            Notifications.warning(t('projects.enterName', 'Please enter a project name'));
            this.cloneNameInput?.focus();
            return;
        }
        
        if (!url) {
            Notifications.warning(t('projects.clone.enterRepoUrl', 'Please enter a repository URL'));
            this.cloneUrlInput?.focus();
            return;
        }
        
        if (!path) {
            Notifications.warning(t('projects.clone.enterLocalPath', 'Please enter a local path'));
            this.clonePathInput?.focus();
            return;
        }
        
        // Disable button during clone
        if (this.cloneModalConfirm) {
            this.cloneModalConfirm.disabled = true;
            this.cloneModalConfirm.innerHTML = `<i class="fas fa-circle-notch fa-spin"></i> ${t('projects.clone.cloning', 'Cloning...')}`;
        }
        
        try {
            const auth = {};
            if (authType === 'token' && this.cloneAuthTokenInput?.value.trim()) {
                auth.token = this.cloneAuthTokenInput.value.trim();
            } else if (authType === 'basic') {
                if (this.cloneAuthUsernameInput?.value.trim()) auth.username = this.cloneAuthUsernameInput.value.trim();
                if (this.cloneAuthPasswordInput?.value.trim()) auth.password = this.cloneAuthPasswordInput.value.trim();
            } else if (authType === 'ssh' && this.cloneAuthSshKeyInput?.value.trim()) {
                auth.sshKeyPath = this.cloneAuthSshKeyInput.value.trim();
            }

            const result = await AppState.api.cloneProject({
                name,
                url,
                path,
                auth: Object.keys(auth).length ? auth : null,
                set_active: true,
            });
            
            if (result.success) {
                const projectId = result.activeProjectId || result.data?.id || null;
                this.activeProjectId = projectId;
                AppState.currentProject = projectId;
                document.dispatchEvent(new CustomEvent('projectChanged', {
                    detail: { projectId, project: result.data || null }
                }));
                document.dispatchEvent(new CustomEvent('projectsChanged', {
                    detail: { action: 'clone', projectId, project: result.data || null }
                }));

                Notifications.success(t('projects.clone.clonedSuccess', 'Repository cloned successfully and set as active workspace'));
                this.hideCloneProjectModal();
                await this.loadProjects();
                if (window.router?.navigate) {
                    window.router.navigate('git');
                }
            } else {
                Notifications.error(result.error || t('projects.clone.failed', 'Failed to clone repository'));
            }
        } catch (error) {
            console.error('Clone error:', error);
            Notifications.error(`${t('projects.clone.failed', 'Failed to clone repository')}: ${error.message}`);
        } finally {
            if (this.cloneModalConfirm) {
                this.cloneModalConfirm.disabled = false;
                this.cloneModalConfirm.innerHTML = `<i class="fab fa-git-alt"></i> ${t('common.confirm', 'Clone')}`;
            }
        }
    }

    // ============================================
    // Utilities
    // ============================================

    formatDate(dateValue) {
        if (!dateValue) return 'Never';
        
        const date = new Date(dateValue);
        const now = new Date();
        const diffMs = now - date;
        const diffSecs = Math.floor(diffMs / 1000);
        const diffMins = Math.floor(diffSecs / 60);
        const diffHours = Math.floor(diffMins / 60);
        const diffDays = Math.floor(diffHours / 24);

        if (diffSecs < 60) return 'Just now';
        if (diffMins < 60) return `${diffMins}m ago`;
        if (diffHours < 24) return `${diffHours}h ago`;
        if (diffDays < 7) return `${diffDays}d ago`;
        
        return date.toLocaleDateString('en-US', { 
            month: 'short', 
            day: 'numeric', 
            year: date.getFullYear() !== now.getFullYear() ? 'numeric' : undefined
        });
    }

    escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }

    truncatePath(path, maxLength) {
        if (!path || path.length <= maxLength) return path;
        return '...' + path.slice(-(maxLength - 3));
    }

    /**
     * Get the currently active project
     */
    getActiveProject() {
        return this.projects.find(p => p.id === this.activeProjectId) || null;
    }
}

// Global instance for access from inline handlers
let ProjectsViewInstance = null;

// Initialize on DOMContentLoaded if not already done by app.js
document.addEventListener('DOMContentLoaded', () => {
    if (!ProjectsViewInstance) {
        ProjectsViewInstance = new ProjectsView();
    }
});
