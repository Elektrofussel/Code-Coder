/**
 * Code-Coder WebUI - Git Integration Module
 * Handles Git UI interactions and API communication
 */

class GitManager {
    constructor() {
        this.currentStatus = null;
        this.currentBranch = '';
        this.branches = [];
        this.commits = [];
        this.selectedFiles = new Set();
        this.diffViewMode = 'list'; // 'list' or 'split'
        
        this.init();
    }

    /**
     * Initialize the Git manager
     */
    init() {
        this.bindEvents();
    }

    /**
     * Bind event handlers
     */
    bindEvents() {
        document.addEventListener('projectChanged', () => {
            this.updateWorkspaceInfo();
            if (AppState.currentView === 'git') {
                this.refresh();
            }
        });

        // Branch selector change
        const branchSelect = document.getElementById('git-branch-select');
        if (branchSelect) {
            branchSelect.addEventListener('change', (e) => {
                this.switchBranch(e.target.value);
            });
        }

        // Stage all button
        const stageAllBtn = document.getElementById('git-stage-all');
        if (stageAllBtn) {
            stageAllBtn.addEventListener('click', () => this.stageAll());
        }

        // Unstage all button
        const unstageAllBtn = document.getElementById('git-unstage-all');
        if (unstageAllBtn) {
            unstageAllBtn.addEventListener('click', () => this.unstageAll());
        }

        // Commit button
        const commitBtn = document.getElementById('git-commit');
        if (commitBtn) {
            commitBtn.addEventListener('click', () => this.showCommitModal());
        }

        // Push button
        const pushBtn = document.getElementById('git-push');
        if (pushBtn) {
            pushBtn.addEventListener('click', () => this.push());
        }

        // Pull button
        const pullBtn = document.getElementById('git-pull');
        if (pullBtn) {
            pullBtn.addEventListener('click', () => this.pull());
        }

        // Refresh button
        const refreshBtn = document.getElementById('git-refresh');
        if (refreshBtn) {
            refreshBtn.addEventListener('click', () => this.refresh());
        }

        // Create branch button
        const createBranchBtn = document.getElementById('git-create-branch');
        if (createBranchBtn) {
            createBranchBtn.addEventListener('click', () => this.showCreateBranchModal());
        }

        // Fetch more commits button
        const loadMoreBtn = document.getElementById('git-load-more');
        if (loadMoreBtn) {
            loadMoreBtn.addEventListener('click', () => this.loadMoreCommits());
        }

        // Commit modal handlers
        const commitModal = document.getElementById('commit-modal');
        if (commitModal) {
            const confirmBtn = document.getElementById('commit-confirm');
            const cancelBtn = document.getElementById('commit-cancel');
            const closeBtn = document.getElementById('commit-modal-close');

            if (confirmBtn) confirmBtn.addEventListener('click', () => this.doCommit());
            if (cancelBtn) cancelBtn.addEventListener('click', () => this.hideCommitModal());
            if (closeBtn) closeBtn.addEventListener('click', () => this.hideCommitModal());
        }

        // Branch modal handlers
        const branchModal = document.getElementById('branch-modal');
        if (branchModal) {
            const confirmBtn = document.getElementById('branch-confirm');
            const cancelBtn = document.getElementById('branch-cancel');
            const closeBtn = document.getElementById('branch-modal-close');

            if (confirmBtn) confirmBtn.addEventListener('click', () => this.doCreateBranch());
            if (cancelBtn) cancelBtn.addEventListener('click', () => this.hideCreateBranchModal());
            if (closeBtn) closeBtn.addEventListener('click', () => this.hideCreateBranchModal());
        }

        // Diff panel close button
        const diffCloseBtn = document.getElementById('git-diff-close');
        if (diffCloseBtn) {
            diffCloseBtn.addEventListener('click', () => {
                const diffPanel = document.getElementById('git-diff-panel');
                if (diffPanel) {
                    diffPanel.classList.remove('active');
                }
            });
        }
    }

    /**
     * Load git status and update UI
     */
    async refresh() {
        const changesList = document.getElementById('git-changes');
        const stagedList = document.getElementById('git-staged');
        const commitsList = document.getElementById('git-commits');
        const branchSelect = document.getElementById('git-branch-select');

        if (changesList) {
            changesList.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading...</span></div>';
        }
        if (stagedList) {
            stagedList.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading...</span></div>';
        }
        if (commitsList) {
            commitsList.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i><span>Loading...</span></div>';
        }
        if (branchSelect) {
            branchSelect.innerHTML = '<option>Loading...</option>';
            branchSelect.disabled = true;
        }

        try {
            const [status, branches, currentBranch, log] = await Promise.all([
                AppState.api.getGitStatus(),
                AppState.api.getGitBranches(),
                AppState.api.getCurrentBranch(),
                AppState.api.getGitLog(10, 0),
            ]);

            const statusData = status.data || status;
            const branchesData = branches.data || branches;
            const branchData = currentBranch.data || currentBranch;
            const logData = log.data || log;

            if (
                statusData.available === false ||
                branchesData.available === false ||
                branchData.available === false ||
                logData.available === false
            ) {
                this.currentStatus = statusData;
                this.branches = [];
                this.currentBranch = '';
                this.commits = [];
                this.renderUnavailableState({
                    message: statusData.reason === 'not_git_repo'
                        ? 'Not a git repository'
                        : 'Project not found',
                    status: 200,
                    data: statusData,
                });
                return;
            }

            this.currentStatus = statusData;
            this.branches = branchesData.branches || [];
            this.currentBranch = branchData.branch || '';
            this.commits = logData.commits || [];

            this.updateUI();
        } catch (error) {
            console.error('Failed to load git status:', error);
            this.renderUnavailableState(error);
        }
    }

    renderUnavailableState(error) {
        this.updateWorkspaceInfo();
        const message = error?.message || 'Failed to load git status';
        const reason = error?.data?.reason || null;
        const isNoProject = reason === 'no_project' || message.includes('Project not found') || error?.status === 404;
        const isNotRepo = reason === 'not_git_repo' || message.includes('Not a git repository') || error?.status === 400;
        const title = isNoProject
            ? 'No active workspace'
            : (isNotRepo ? 'Workspace is not a Git repository' : 'Failed to load git status');
        const hint = isNoProject
            ? 'Clone a repository or select a project first.'
            : (isNotRepo ? 'Select a different workspace or clone a repository into a new project.' : message);
        const icon = isNoProject ? 'folder-tree' : (isNotRepo ? 'folder-open' : 'exclamation-circle');
        const actions = (isNoProject || isNotRepo) ? `
            <div class="empty-actions">
                <button class="btn btn-primary" id="git-empty-clone">
                    <i class="fab fa-git-alt"></i>
                    Clone Repository
                </button>
                <button class="btn btn-secondary" id="git-empty-projects">
                    <i class="fas fa-folder-open"></i>
                    Open Projects
                </button>
            </div>
        ` : '';
        const html = `
            <div class="empty-state">
                <i class="fas fa-${icon}"></i>
                <p>${title}</p>
                <small>${this.escapeHtml(hint)}</small>
                ${actions}
            </div>
        `;

        const changesList = document.getElementById('git-changes');
        const stagedList = document.getElementById('git-staged');
        const commitsList = document.getElementById('git-commits');
        const branchName = document.getElementById('git-branch-name');
        const branchSelect = document.getElementById('git-branch-select');
        const ahead = document.getElementById('git-ahead');
        const behind = document.getElementById('git-behind');
        const loadMoreBtn = document.getElementById('git-load-more');

        if (changesList) changesList.innerHTML = html;
        if (stagedList) stagedList.innerHTML = html;
        if (commitsList) commitsList.innerHTML = html;
        if (branchName) branchName.textContent = isNoProject ? t('git.noWorkspaceSelected', 'No workspace') : (isNotRepo ? t('git.gitRequired', 'Git repository required') : '-');
        if (branchSelect) {
            branchSelect.innerHTML = `<option>${isNoProject ? t('git.selectWorkspaceFirst', 'Select a workspace first') : t('git.gitRequired', 'Git repository required')}</option>`;
            branchSelect.disabled = true;
        }
        if (ahead) ahead.textContent = '0';
        if (behind) behind.textContent = '0';
        if (loadMoreBtn) loadMoreBtn.disabled = true;

        document.getElementById('git-empty-clone')?.addEventListener('click', () => {
            if (AppState.projectsView?.showCloneProjectModal) {
                AppState.projectsView.showCloneProjectModal();
            } else if (window.router?.navigate) {
                window.router.navigate('projects');
            }
        });

        document.getElementById('git-empty-projects')?.addEventListener('click', () => {
            if (window.router?.navigate) {
                window.router.navigate('projects');
            }
        });
    }

    /**
     * Update all UI elements with current data
     */
    updateUI() {
        this.updateWorkspaceInfo();
        this.updateBranchSelector();
        this.updateStats();
        this.updateChangesList();
        this.updateStagedList();
        this.updateCommitsList();
    }

    updateWorkspaceInfo() {
        const workspaceName = document.getElementById('git-workspace-name');
        const workspacePath = document.getElementById('git-workspace-path');
        if (!workspaceName || !workspacePath) return;

        const activeProject = AppState.projectsView?.getActiveProject?.() || null;
        if (activeProject) {
            workspaceName.textContent = activeProject.name || 'Unnamed workspace';
            workspacePath.textContent = activeProject.path || activeProject.root || '';
            return;
        }

        workspaceName.textContent = t('git.noWorkspaceSelected', 'No workspace selected');
        workspacePath.textContent = t('git.selectProjectHint', 'Select or clone a project to use Git.');
    }

    /**
     * Update branch selector dropdown
     */
    updateBranchSelector() {
        const branchSelect = document.getElementById('git-branch-select');
        if (!branchSelect) return;
        branchSelect.disabled = false;

        const localBranches = this.branches.filter(b => !b.remote);
        
        branchSelect.innerHTML = localBranches.map(b => 
            `<option value="${this.escapeHtml(b.name)}" ${b.current ? 'selected' : ''}>${this.escapeHtml(b.name)}</option>`
        ).join('');
    }

    /**
     * Update git stats (ahead/behind)
     */
    updateStats() {
        const aheadEl = document.getElementById('git-ahead');
        const behindEl = document.getElementById('git-behind');
        const branchNameEl = document.getElementById('git-branch-name');

        if (aheadEl) aheadEl.textContent = this.currentStatus?.ahead || 0;
        if (behindEl) behindEl.textContent = this.currentStatus?.behind || 0;
        if (branchNameEl) branchNameEl.textContent = this.currentBranch;
    }

    /**
     * Update the unstaged changes list
     */
    updateChangesList() {
        const changesList = document.getElementById('git-changes');
        if (!changesList) return;

        const modified = this.currentStatus?.modified || [];
        const untracked = this.currentStatus?.untracked || [];
        const deleted = this.currentStatus?.deleted || [];

        const allChanges = [
            ...modified.map(f => ({ path: f, status: 'modified' })),
            ...untracked.map(f => ({ path: f, status: 'untracked' })),
            ...deleted.map(f => ({ path: f, status: 'deleted' })),
        ];

        if (allChanges.length === 0) {
            changesList.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-check-circle"></i>
                    <p>${t('git.noUnstagedChanges', 'No unstaged changes')}</p>
                </div>
            `;
            return;
        }

        changesList.innerHTML = allChanges.map(c => `
            <div class="file-change ${c.status}" data-path="${this.escapeHtml(c.path)}">
                <input type="checkbox" class="file-checkbox" data-path="${this.escapeHtml(c.path)}">
                <i class="fas fa-${this.getStatusIcon(c.status)}"></i>
                <span class="file-path" title="${this.escapeHtml(c.path)}">${this.escapeHtml(c.path)}</span>
                <div class="file-actions">
                    <button class="btn-icon btn-stage-file" title="Stage file" data-path="${this.escapeHtml(c.path)}">
                        <i class="fas fa-plus"></i>
                    </button>
                    <button class="btn-icon btn-diff-file" title="View diff" data-path="${this.escapeHtml(c.path)}">
                        <i class="fas fa-code"></i>
                    </button>
                </div>
            </div>
        `).join('');

        // Bind file action handlers
        changesList.querySelectorAll('.btn-stage-file').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const path = e.currentTarget.dataset.path;
                this.stageFile(path);
            });
        });

        changesList.querySelectorAll('.btn-diff-file').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const path = e.currentTarget.dataset.path;
                this.showDiff(path);
            });
        });

        changesList.querySelectorAll('.file-checkbox').forEach(cb => {
            cb.addEventListener('change', (e) => {
                const path = e.target.dataset.path;
                if (e.target.checked) {
                    this.selectedFiles.add(path);
                } else {
                    this.selectedFiles.delete(path);
                }
            });
        });
    }

    /**
     * Update the staged changes list
     */
    updateStagedList() {
        const stagedList = document.getElementById('git-staged');
        if (!stagedList) return;

        const staged = this.currentStatus?.staged || [];
        const renamed = this.currentStatus?.renamed || [];

        const allStaged = [
            ...staged.map(f => ({ path: f, status: 'staged' })),
            ...renamed.map(f => ({ path: f, status: 'renamed' })),
        ];

        if (allStaged.length === 0) {
            stagedList.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-inbox"></i>
                    <p>${t('git.noStagedChanges', 'No staged changes')}</p>
                    <small>${t('git.stageHint', 'Stage files to prepare for commit')}</small>
                </div>
            `;
            return;
        }

        stagedList.innerHTML = allStaged.map(c => `
            <div class="file-change ${c.status}" data-path="${this.escapeHtml(c.path)}">
                <i class="fas fa-${this.getStatusIcon(c.status)}"></i>
                <span class="file-path" title="${this.escapeHtml(c.path)}">${this.escapeHtml(c.path)}</span>
                <div class="file-actions">
                    <button class="btn-icon btn-unstage-file" title="Unstage file" data-path="${this.escapeHtml(c.path)}">
                        <i class="fas fa-minus"></i>
                    </button>
                    <button class="btn-icon btn-diff-staged" title="View staged diff" data-path="${this.escapeHtml(c.path)}">
                        <i class="fas fa-code"></i>
                    </button>
                </div>
            </div>
        `).join('');

        // Bind unstage handlers
        stagedList.querySelectorAll('.btn-unstage-file').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const path = e.currentTarget.dataset.path;
                this.unstageFile(path);
            });
        });

        stagedList.querySelectorAll('.btn-diff-staged').forEach(btn => {
            btn.addEventListener('click', (e) => {
                const path = e.currentTarget.dataset.path;
                this.showDiff(path, true);
            });
        });
    }

    /**
     * Update the commits list
     */
    updateCommitsList() {
        const commitsList = document.getElementById('git-commits');
        if (!commitsList) return;
        const loadMoreBtn = document.getElementById('git-load-more');

        if (this.commits.length === 0) {
            commitsList.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-history"></i>
                    <p>${t('git.noCommitsYet', 'No commits yet')}</p>
                </div>
            `;
            if (loadMoreBtn) loadMoreBtn.disabled = true;
            return;
        }

        if (loadMoreBtn) loadMoreBtn.disabled = false;

        commitsList.innerHTML = this.commits.map(commit => {
            const date = new Date(commit.timestamp * 1000);
            const dateStr = date.toLocaleDateString();
            const timeStr = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            
            return `
                <div class="commit-item" data-hash="${commit.hash}">
                    <div class="commit-avatar">
                        <span class="commit-hash">${commit.shortHash}</span>
                    </div>
                    <div class="commit-content">
                        <div class="commit-message" title="${this.escapeHtml(commit.message)}">
                            ${this.escapeHtml(commit.message.split('\n')[0])}
                        </div>
                        <div class="commit-meta">
                            <span class="commit-author">${this.escapeHtml(commit.author)}</span>
                            <span class="commit-date">${dateStr} ${timeStr}</span>
                        </div>
                    </div>
                </div>
            `;
        }).join('');
    }

    /**
     * Get icon class for file status
     */
    getStatusIcon(status) {
        const icons = {
            'modified': 'edit',
            'added': 'plus',
            'deleted': 'minus',
            'untracked': 'question',
            'staged': 'check',
            'renamed': 'arrow-right',
        };
        return icons[status] || 'circle';
    }

    /**
     * Stage a single file
     */
    async stageFile(path) {
        try {
            await AppState.api.stageFiles([path]);
            Notifications.success(t('git.stagedFile', 'Staged {path}', { path }));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedStage', 'Failed to stage {path}', { path }));
        }
    }

    /**
     * Stage all changes
     */
    async stageAll() {
        try {
            await AppState.api.stageFiles([]);
            Notifications.success(t('git.allStaged', 'All changes staged'));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedStageChanges', 'Failed to stage changes'));
        }
    }

    /**
     * Unstage a single file
     */
    async unstageFile(path) {
        try {
            await AppState.api.unstageFiles([path]);
            Notifications.success(t('git.unstagedFile', 'Unstaged {path}', { path }));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedUnstage', 'Failed to unstage {path}', { path }));
        }
    }

    /**
     * Unstage all changes
     */
    async unstageAll() {
        try {
            await AppState.api.unstageFiles([]);
            Notifications.success(t('git.allUnstaged', 'All changes unstaged'));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedUnstageChanges', 'Failed to unstage changes'));
        }
    }

    /**
     * Switch to a different branch
     */
    async switchBranch(branchName) {
        try {
            await AppState.api.switchBranch(branchName);
            Notifications.success(t('git.switchedBranch', 'Switched to branch {name}', { name: branchName }));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedSwitchBranch', 'Failed to switch branch: {error}', { error: error.message }));
        }
    }

    /**
     * Show diff for a file
     */
    async showDiff(path, staged = false) {
        const diffPanel = document.getElementById('git-diff-panel');
        const diffContent = document.getElementById('git-diff-content');
        const diffTitle = document.getElementById('git-diff-title');

        if (!diffPanel || !diffContent) return;

        diffPanel.classList.add('active');
        if (diffTitle) diffTitle.textContent = `${t('git.diff', 'Diff')}: ${path}`;
        
        diffContent.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i></div>';

        try {
            const diff = await AppState.api.getGitDiff(path, staged);
            this.renderDiff(diffContent, diff.data || diff);
        } catch (error) {
            diffContent.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-exclamation-circle"></i>
                    <p>${t('git.failedDiff', 'Failed to load diff')}</p>
                </div>
            `;
        }
    }

    /**
     * Render diff content
     */
    renderDiff(container, diffData) {
        if (!diffData.files || diffData.files.length === 0) {
            container.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-file-alt"></i>
                    <p>${t('git.noChanges', 'No changes')}</p>
                </div>
            `;
            return;
        }

        const file = diffData.files[0];
        let html = '<div class="diff-view">';

        file.hunks.forEach(hunk => {
            html += '<div class="diff-hunk">';
            hunk.lines.forEach(line => {
                const lineClass = line.type === 'hunk' ? 'hunk-header' : 
                                  line.type === 'addition' ? 'addition' :
                                  line.type === 'deletion' ? 'deletion' : 'context';
                html += `<div class="diff-line ${lineClass}"><pre>${this.escapeHtml(line.content)}</pre></div>`;
            });
            html += '</div>';
        });

        html += '</div>';
        container.innerHTML = html;
    }

    /**
     * Show commit modal
     */
    showCommitModal() {
        const modal = document.getElementById('commit-modal');
        const textarea = document.getElementById('commit-message');
        
        if (modal) {
            modal.classList.add('active');
            if (textarea) {
                textarea.value = '';
                textarea.focus();
            }
        }
    }

    /**
     * Hide commit modal
     */
    hideCommitModal() {
        const modal = document.getElementById('commit-modal');
        if (modal) {
            modal.classList.remove('active');
        }
    }

    /**
     * Perform commit
     */
    async doCommit() {
        const messageInput = document.getElementById('commit-message');
        const message = messageInput?.value?.trim();

        if (!message) {
            Notifications.warning(t('git.enterCommitMessage', 'Please enter a commit message'));
            return;
        }

        this.hideCommitModal();

        try {
            const result = await AppState.api.commit(message);
            Notifications.success(t('git.commitSuccess', 'Changes committed successfully'));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedCommit', 'Failed to commit: {error}', { error: error.message }));
        }
    }

    /**
     * Show create branch modal
     */
    showCreateBranchModal() {
        const modal = document.getElementById('branch-modal');
        const input = document.getElementById('branch-name');
        
        if (modal) {
            modal.classList.add('active');
            if (input) {
                input.value = '';
                input.focus();
            }
        }
    }

    /**
     * Hide create branch modal
     */
    hideCreateBranchModal() {
        const modal = document.getElementById('branch-modal');
        if (modal) {
            modal.classList.remove('active');
        }
    }

    /**
     * Create new branch
     */
    async doCreateBranch() {
        const nameInput = document.getElementById('branch-name');
        const checkoutCheck = document.getElementById('branch-checkout');
        const name = nameInput?.value?.trim();
        const checkout = checkoutCheck?.checked || false;

        if (!name) {
            Notifications.warning(t('git.enterBranchName', 'Please enter a branch name'));
            return;
        }

        this.hideCreateBranchModal();

        try {
            await AppState.api.createBranch(name, null, checkout);
            Notifications.success(checkout ? t('git.branchCreatedCheckedOut', "Branch '{name}' created and checked out", { name }) : t('git.branchCreated', "Branch '{name}' created", { name }));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedCreateBranch', 'Failed to create branch: {error}', { error: error.message }));
        }
    }

    /**
     * Push changes to remote
     */
    async push() {
        try {
            await AppState.api.push();
            Notifications.success(t('git.pushSuccess', 'Pushed successfully'));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedPush', 'Failed to push: {error}', { error: error.message }));
        }
    }

    /**
     * Pull changes from remote
     */
    async pull() {
        try {
            await AppState.api.pull();
            Notifications.success(t('git.pullSuccess', 'Pulled successfully'));
            this.refresh();
        } catch (error) {
            Notifications.error(t('git.failedPull', 'Failed to pull: {error}', { error: error.message }));
        }
    }

    /**
     * Load more commits
     */
    async loadMoreCommits() {
        const loadMoreBtn = document.getElementById('git-load-more');
        if (loadMoreBtn) {
            loadMoreBtn.disabled = true;
            loadMoreBtn.innerHTML = '<i class="fas fa-circle-notch fa-spin"></i>';
        }

        try {
            const skip = this.commits.length;
            const log = await AppState.api.getGitLog(10, skip);
            const newCommits = log.data?.commits || log.commits || [];
            
            this.commits.push(...newCommits);
            this.updateCommitsList();

            if (loadMoreBtn) {
                loadMoreBtn.disabled = false;
                loadMoreBtn.innerHTML = t('git.loadMore', 'Load More');
                
                if (newCommits.length === 0) {
                    loadMoreBtn.style.display = 'none';
                }
            }
        } catch (error) {
            if (loadMoreBtn) {
                loadMoreBtn.disabled = false;
                loadMoreBtn.innerHTML = t('git.loadMore', 'Load More');
            }
            Notifications.error(t('git.failedLoadMore', 'Failed to load more commits'));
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

// Initialize GitManager when DOM is ready
let Git;
document.addEventListener('DOMContentLoaded', () => {
    Git = new GitManager();
});
