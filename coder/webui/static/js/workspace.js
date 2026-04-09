/**
 * Code-Coder WebUI - Workspace View
 * File browser and editor with tree view, breadcrumb navigation, and drag & drop upload
 */

// ============================================
// Workspace View Class
// ============================================
class WorkspaceView {
    constructor() {
        this.rootElement = document.getElementById('file-tree');
        this.editorTabs = document.getElementById('editor-tabs');
        this.editorContent = document.getElementById('editor-content');
        this.explorerHeader = document.querySelector('.explorer-header span');
        this.explorerActions = document.querySelector('.explorer-actions');
        
        this.currentPath = '/';
        this.expandedFolders = new Set();
        this.openFiles = new Map(); // path -> {element, content, modified}
        this.activeFile = null;
        this.currentProject = null;
        this.fileTreeData = null;
        this.dragOverElement = null;
        this.autoSaveTimer = null;
        
        // Editor instance (CodeMirror will be integrated later)
        this.editor = null;
        
        this.init();
    }
    
    init() {
        this.bindElements();
        this.bindEvents();
        this.createModals();
    }
    
    bindElements() {
        // Explorer action buttons
        this.btnNewFile = document.getElementById('btn-new-file');
        this.btnNewFolder = document.getElementById('btn-new-folder');
        this.btnRefresh = document.getElementById('btn-refresh');
        this.btnUp = document.getElementById('workspace-up-btn');
        this.btnUpload = document.getElementById('btn-upload');
    }
    
    bindEvents() {
        // Explorer actions
        this.btnNewFile?.addEventListener('click', () => this.showCreateModal('file'));
        this.btnNewFolder?.addEventListener('click', () => this.showCreateModal('directory'));
        this.btnRefresh?.addEventListener('click', () => this.refresh());
        this.btnUp?.addEventListener('click', () => this.navigateUp());
        this.btnUpload?.addEventListener('click', () => this.showUploadDialog());
        
        // Drag and drop for file upload
        this.rootElement?.addEventListener('dragover', (e) => this.handleDragOver(e));
        this.rootElement?.addEventListener('dragleave', (e) => this.handleDragLeave(e));
        this.rootElement?.addEventListener('drop', (e) => this.handleDrop(e));
        
        // Keyboard shortcuts
        document.addEventListener('keydown', (e) => this.handleKeyDown(e));
    }
    
    createModals() {
        // Create File/Folder Modal
        this.createModal = document.createElement('div');
        this.createModal.className = 'modal';
        this.createModal.id = 'create-item-modal';
        this.createModal.innerHTML = `
            <div class="modal-overlay"></div>
            <div class="modal-content modal-small">
                <div class="modal-header">
                    <h3><i class="fas fa-plus"></i> <span id="create-modal-title">${t('workspace.createFile', 'Create File')}</span></h3>
                    <button class="modal-close" id="create-modal-close">
                        <i class="fas fa-times"></i>
                    </button>
                </div>
                <div class="modal-body">
                    <div class="form-group">
                        <label for="create-item-name">${t('projects.clone.projectName', 'Name')}</label>
                        <input type="text" id="create-item-name" placeholder="${t('workspace.enterName', 'Enter name...')}">
                    </div>
                    <p class="modal-hint" id="create-modal-hint">${t('workspace.createFile', 'Create File')}</p>
                </div>
                <div class="modal-footer">
                    <button class="btn btn-secondary" id="create-modal-cancel">${t('common.cancel', 'Cancel')}</button>
                    <button class="btn btn-primary" id="create-modal-confirm">
                        <i class="fas fa-plus"></i> ${t('workspace.create', 'Create')}
                    </button>
                </div>
            </div>
        `;
        document.body.appendChild(this.createModal);
        
        // Bind create modal events
        document.getElementById('create-modal-close')?.addEventListener('click', () => this.hideCreateModal());
        document.getElementById('create-modal-cancel')?.addEventListener('click', () => this.hideCreateModal());
        document.getElementById('create-modal-confirm')?.addEventListener('click', () => this.handleCreate());
        this.createModal.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideCreateModal());
        document.getElementById('create-item-name')?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') this.handleCreate();
        });
        
        // Delete Confirmation Modal
        this.deleteModal = document.createElement('div');
        this.deleteModal.className = 'modal';
        this.deleteModal.id = 'delete-file-modal';
        this.deleteModal.innerHTML = `
            <div class="modal-overlay"></div>
            <div class="modal-content modal-small">
                <div class="modal-header">
                    <h3><i class="fas fa-exclamation-triangle"></i> ${t('workspace.deleteItem', 'Delete Item')}</h3>
                    <button class="modal-close" id="delete-file-modal-close">
                        <i class="fas fa-times"></i>
                    </button>
                </div>
                <div class="modal-body">
                    <p>Are you sure you want to delete <strong id="delete-file-name"></strong>?</p>
                    <p class="modal-warning" id="delete-file-warning"></p>
                </div>
                <div class="modal-footer">
                    <button class="btn btn-secondary" id="delete-file-modal-cancel">${t('common.cancel', 'Cancel')}</button>
                    <button class="btn btn-danger" id="delete-file-modal-confirm">
                        <i class="fas fa-trash"></i> ${t('common.delete', 'Delete')}
                    </button>
                </div>
            </div>
        `;
        document.body.appendChild(this.deleteModal);
        
        // Bind delete modal events
        document.getElementById('delete-file-modal-close')?.addEventListener('click', () => this.hideDeleteModal());
        document.getElementById('delete-file-modal-cancel')?.addEventListener('click', () => this.hideDeleteModal());
        document.getElementById('delete-file-modal-confirm')?.addEventListener('click', () => this.handleDelete());
        this.deleteModal.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideDeleteModal());
        
        // Rename Modal
        this.renameModal = document.createElement('div');
        this.renameModal.className = 'modal';
        this.renameModal.id = 'rename-item-modal';
        this.renameModal.innerHTML = `
            <div class="modal-overlay"></div>
            <div class="modal-content modal-small">
                <div class="modal-header">
                    <h3><i class="fas fa-edit"></i> ${t('workspace.rename', 'Rename')}</h3>
                    <button class="modal-close" id="rename-modal-close">
                        <i class="fas fa-times"></i>
                    </button>
                </div>
                <div class="modal-body">
                    <div class="form-group">
                        <label for="rename-item-name">${t('workspace.newName', 'New Name')}</label>
                        <input type="text" id="rename-item-name" placeholder="${t('workspace.enterNewName', 'Enter new name...')}">
                    </div>
                </div>
                <div class="modal-footer">
                    <button class="btn btn-secondary" id="rename-modal-cancel">${t('common.cancel', 'Cancel')}</button>
                    <button class="btn btn-primary" id="rename-modal-confirm">
                        <i class="fas fa-check"></i> ${t('workspace.rename', 'Rename')}
                    </button>
                </div>
            </div>
        `;
        document.body.appendChild(this.renameModal);
        
        // Bind rename modal events
        document.getElementById('rename-modal-close')?.addEventListener('click', () => this.hideRenameModal());
        document.getElementById('rename-modal-cancel')?.addEventListener('click', () => this.hideRenameModal());
        document.getElementById('rename-modal-confirm')?.addEventListener('click', () => this.handleRename());
        this.renameModal.querySelector('.modal-overlay')?.addEventListener('click', () => this.hideRenameModal());
        document.getElementById('rename-item-name')?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') this.handleRename();
        });
    }
    
    // ============================================
    // Data Loading
    // ============================================
    
    async refresh() {
        await this.loadWorkspace();
    }
    
    async loadWorkspace() {
        if (!AppState.currentProject) {
            this.updateCurrentPath('/');
            this.showNoProjectState();
            return;
        }
        
        this.currentProject = AppState.currentProject;
        if (!this.currentPath) {
            this.updateCurrentPath('/');
        }
        this.rootElement.innerHTML = '<div class="loading-state"><i class="fas fa-circle-notch fa-spin"></i></div>';
        
        try {
            const response = await AppState.api.getWorkspace('', this.currentProject);
            this.fileTreeData = response.data || response;
            this.renderFileTree();
        } catch (error) {
            console.error('Failed to load workspace:', error);
            this.showError(`${t('workspace.failedLoad', 'Failed to load')}: ${error.message}`);
        }
    }
    
    async loadDirectory(path, container, level = 0) {
        try {
            const response = await AppState.api.getWorkspace(path, this.currentProject);
            const data = response.data || response;
            this.renderItems(data.items || data, container, level);
        } catch (error) {
            console.error('Failed to load directory:', error);
            container.innerHTML = `<div class="file-tree-error">${t('workspace.failedLoad', 'Failed to load')}</div>`;
        }
    }
    
    // ============================================
    // Rendering
    // ============================================
    
    showNoProjectState() {
        this.rootElement.innerHTML = `
            <div class="empty-state">
                <i class="fas fa-folder-open"></i>
                <p>${t('workspace.noActiveProject', 'No active project')}</p>
                <small>${t('workspace.selectProjectFirst', 'Please select a project from the Projects view')}</small>
            </div>
        `;
    }
    
    showError(message) {
        this.rootElement.innerHTML = `
            <div class="empty-state">
                <i class="fas fa-exclamation-circle"></i>
                <p>${this.escapeHtml(message)}</p>
                <button class="btn btn-secondary" onclick="WorkspaceViewInstance.refresh()">
                    <i class="fas fa-redo"></i> ${t('projects.retry', 'Retry')}
                </button>
            </div>
        `;
    }
    
    renderFileTree() {
        if (!this.rootElement) return;
        this.updateCurrentPath(this.currentPath || '/');
        
        this.rootElement.innerHTML = '';
        
        const items = this.fileTreeData?.items || [];
        if (items.length === 0) {
            this.rootElement.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-folder"></i>
                    <p>${t('workspace.emptyFolder', 'Empty folder')}</p>
                </div>
            `;
            return;
        }
        
        this.renderItems(items, this.rootElement, 0);
    }
    
    renderItems(items, container, level = 0) {
        // Sort: directories first, then alphabetically
        const sortedItems = [...items].sort((a, b) => {
            if (a.type === b.type) {
                return a.name.localeCompare(b.name);
            }
            return a.type === 'directory' ? -1 : 1;
        });
        
        sortedItems.forEach(item => {
            const element = this.createFileTreeItem(item, level);
            container.appendChild(element);
        });
    }
    
    createFileTreeItem(item, level) {
        const element = document.createElement('div');
        element.className = `file-tree-item ${item.type}`;
        element.dataset.path = item.path;
        element.dataset.type = item.type;
        element.dataset.level = String(level);
        element.style.paddingLeft = `${level * 16 + 8}px`;
        
        const isExpanded = this.expandedFolders.has(item.path);
        const hasChildren = item.type === 'directory';
        
        element.innerHTML = `
            <div class="file-tree-item-content">
                ${hasChildren ? `
                    <span class="expand-icon ${isExpanded ? 'expanded' : ''}">
                        <i class="fas fa-chevron-right"></i>
                    </span>
                ` : '<span class="expand-icon placeholder"></span>'}
                <span class="file-icon">
                    <i class="fas ${this.getFileIcon(item)}"></i>
                </span>
                <span class="file-name" title="${this.escapeHtml(item.name)}">${this.escapeHtml(item.name)}</span>
            </div>
            ${hasChildren ? `<div class="file-tree-children" style="display: ${isExpanded ? 'block' : 'none'}"></div>` : ''}
        `;
        
        // Bind click events
        const content = element.querySelector('.file-tree-item-content');
        content.addEventListener('click', (e) => this.handleItemClick(e, item, element));
        
        // Context menu
        content.addEventListener('contextmenu', (e) => this.handleContextMenu(e, item));
        
        // Drag and drop for directories
        if (item.type === 'directory') {
            element.addEventListener('dragover', (e) => {
                e.preventDefault();
                e.stopPropagation();
                element.classList.add('drag-over');
            });
            element.addEventListener('dragleave', (e) => {
                element.classList.remove('drag-over');
            });
            element.addEventListener('drop', (e) => {
                e.preventDefault();
                e.stopPropagation();
                element.classList.remove('drag-over');
                this.handleDropOnFolder(e, item.path);
            });
        }
        
        return element;
    }
    
    getFileIcon(item) {
        if (item.type === 'directory') {
            return 'fa-folder';
        }
        
        const ext = item.name.split('.').pop()?.toLowerCase();
        const iconMap = {
            'py': 'fa-python',
            'js': 'fa-js',
            'ts': 'fa-js',
            'html': 'fa-html5',
            'css': 'fa-css3-alt',
            'scss': 'fa-css3-alt',
            'json': 'fa-code',
            'md': 'fa-markdown',
            'txt': 'fa-file-alt',
            'yml': 'fa-cog',
            'yaml': 'fa-cog',
            'xml': 'fa-code',
            'sql': 'fa-database',
            'sh': 'fa-terminal',
            'bash': 'fa-terminal',
            'jpg': 'fa-image',
            'jpeg': 'fa-image',
            'png': 'fa-image',
            'gif': 'fa-image',
            'svg': 'fa-image',
            'pdf': 'fa-file-pdf',
            'zip': 'fa-file-archive',
            'tar': 'fa-file-archive',
            'gz': 'fa-file-archive',
        };
        
        return iconMap[ext] || 'fa-file-code';
    }
    
    // ============================================
    // Event Handlers
    // ============================================
    
    async handleItemClick(e, item, element) {
        e.stopPropagation();
        
        if (item.type === 'directory') {
            this.updateCurrentPath(item.path);
            // Toggle expand/collapse
            const childrenContainer = element.querySelector('.file-tree-children');
            const expandIcon = element.querySelector('.expand-icon');
            
            if (this.expandedFolders.has(item.path)) {
                // Collapse
                this.expandedFolders.delete(item.path);
                childrenContainer.style.display = 'none';
                expandIcon?.classList.remove('expanded');
            } else {
                // Expand
                this.expandedFolders.add(item.path);
                expandIcon?.classList.add('expanded');
                
                if (childrenContainer.children.length === 0) {
                    // Load children
                    await this.loadDirectory(item.path, childrenContainer, Number(element.dataset.level || 0) + 1);
                }
                childrenContainer.style.display = 'block';
            }
        } else {
            // Open file
            await this.openFile(item.path);
        }
    }
    
    handleContextMenu(e, item) {
        e.preventDefault();
        
        // Remove existing context menu
        const existing = document.querySelector('.context-menu');
        existing?.remove();
        
        // Create context menu
        const menu = document.createElement('div');
        menu.className = 'context-menu';
        menu.style.left = `${e.pageX}px`;
        menu.style.top = `${e.pageY}px`;
        
        const actions = [
            { label: t('workspace.open', 'Open'), icon: 'fa-eye', action: () => this.openFile(item.path), show: item.type === 'file' },
            { label: t('workspace.download', 'Download'), icon: 'fa-download', action: () => this.downloadFile(item.path), show: item.type === 'file' },
            { label: t('workspace.rename', 'Rename'), icon: 'fa-edit', action: () => this.showRenameModal(item) },
            { label: t('common.delete', 'Delete'), icon: 'fa-trash', action: () => this.showDeleteModal(item), danger: true },
        ];
        
        menu.innerHTML = actions
            .filter(a => a.show !== false)
            .map(a => `
                <div class="context-menu-item ${a.danger ? 'danger' : ''}" data-action="${actions.indexOf(a)}">
                    <i class="fas ${a.icon}"></i>
                    <span>${a.label}</span>
                </div>
            `).join('');
        
        document.body.appendChild(menu);
        
        // Bind actions
        menu.querySelectorAll('.context-menu-item').forEach((el, i) => {
            el.addEventListener('click', () => {
                actions[parseInt(el.dataset.action)].action();
                menu.remove();
            });
        });
        
        // Close on click outside
        const closeMenu = (evt) => {
            if (!menu.contains(evt.target)) {
                menu.remove();
                document.removeEventListener('click', closeMenu);
            }
        };
        setTimeout(() => document.addEventListener('click', closeMenu), 0);
    }
    
    // ============================================
    // File Operations
    // ============================================
    
    async openFile(path) {
        if (this.openFiles.has(path)) {
            this.activateFileTab(path);
            return;
        }
        
        try {
            this.updateCurrentPath(path.split('/').slice(0, -1).join('/') || '/');
            const response = await AppState.api.getFileContent(path, this.currentProject);
            const data = response.data || response;
            
            this.addFileTab(path, data.content);
        } catch (error) {
            if (error.data?.is_binary) {
                Notifications.warning(t('workspace.binaryNotEditable', 'Cannot open binary file for editing'));
            } else {
                Notifications.error(t('workspace.failedOpen', 'Failed to open file: {error}', { error: error.message }));
            }
        }
    }
    
    addFileTab(path, content) {
        const fileName = path.split('/').pop();
        
        this.openFiles.set(path, {
            path,
            name: fileName,
            content,
            modified: false,
        });
        
        this.renderTabs();
        this.activateFileTab(path);
    }
    
    renderTabs() {
        if (!this.editorTabs) return;
        
        if (this.openFiles.size === 0) {
            this.editorTabs.innerHTML = `
                <div class="empty-state">
                    <i class="fas fa-file-code"></i>
                    <p>${t('workspace.selectFile', 'Select a file to view or edit')}</p>
                </div>
            `;
            this.editorContent.innerHTML = '';
            return;
        }
        
        this.editorTabs.innerHTML = Array.from(this.openFiles.values()).map(file => `
            <div class="editor-tab ${file.path === this.activeFile ? 'active' : ''}" data-path="${this.escapeHtml(file.path)}">
                <span class="tab-name">${this.escapeHtml(file.name)}${file.modified ? ' *' : ''}</span>
                <button class="tab-close" data-path="${this.escapeHtml(file.path)}">
                    <i class="fas fa-times"></i>
                </button>
            </div>
        `).join('');
        
        // Bind tab events
        this.editorTabs.querySelectorAll('.editor-tab').forEach(tab => {
            tab.addEventListener('click', (e) => {
                if (!e.target.closest('.tab-close')) {
                    this.activateFileTab(tab.dataset.path);
                }
            });
        });
        
        this.editorTabs.querySelectorAll('.tab-close').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                this.closeFileTab(btn.dataset.path);
            });
        });
    }
    
    activateFileTab(path) {
        this.activeFile = path;
        this.renderTabs();
        
        const file = this.openFiles.get(path);
        if (file) {
            this.renderEditor(file);
        }
    }
    
    closeFileTab(path) {
        this.openFiles.delete(path);
        
        if (this.activeFile === path) {
            // Activate another tab
            const remaining = Array.from(this.openFiles.keys());
            this.activeFile = remaining.length > 0 ? remaining[0] : null;
        }
        
        this.renderTabs();
        
        if (this.activeFile) {
            this.activateFileTab(this.activeFile);
        }
    }
    
    renderEditor(file) {
        if (!this.editorContent) return;
        
        // Simple textarea editor for now - CodeMirror integration later
        this.editorContent.innerHTML = `
            <textarea 
                id="file-editor" 
                class="file-editor-textarea"
                spellcheck="false"
            >${this.escapeHtml(file.content)}</textarea>
        `;
        
        const textarea = document.getElementById('file-editor');
        if (textarea) {
            textarea.addEventListener('input', () => {
                file.content = textarea.value;
                file.modified = true;
                this.renderTabs();
                this.scheduleAutoSave();
            });
            
            // Auto-focus
            textarea.focus();
        }
    }
    
    async saveActiveFile() {
        if (!this.activeFile) return;
        
        const file = this.openFiles.get(this.activeFile);
        if (!file || !file.modified) return;
        
        try {
            await AppState.api.saveFile(file.path, file.content, this.currentProject);
            file.modified = false;
            this.renderTabs();
            Notifications.success(t('workspace.saved', 'Saved: {name}', { name: file.name }));
        } catch (error) {
            Notifications.error(t('workspace.failedSave', 'Failed to save file: {error}', { error: error.message }));
        }
    }

    scheduleAutoSave() {
        let settings = {};
        try {
            settings = JSON.parse(window.SafeStorage?.get('cc-settings') || '{}');
        } catch {}
        if (settings.autoSave === false) {
            return;
        }

        if (this.autoSaveTimer) {
            clearTimeout(this.autoSaveTimer);
        }
        this.autoSaveTimer = setTimeout(() => {
            this.saveActiveFile();
            this.autoSaveTimer = null;
        }, 800);
    }
    
    async downloadFile(path) {
        try {
            const projectId = AppState.currentProject;
            const url = `${AppState.api.baseUrl}/workspace/${encodeURIComponent(path)}/download?project=${projectId}`;
            
            // Create temporary link for download
            const link = document.createElement('a');
            link.href = url;
            link.download = path.split('/').pop();
            document.body.appendChild(link);
            link.click();
            document.body.removeChild(link);
        } catch (error) {
            Notifications.error(t('workspace.failedDownload', 'Failed to download file: {error}', { error: error.message }));
        }
    }
    
    // ============================================
    // Drag & Drop
    // ============================================
    
    handleDragOver(e) {
        e.preventDefault();
        e.dataTransfer.dropEffect = 'copy';
        this.rootElement?.classList.add('drag-over');
    }
    
    handleDragLeave(e) {
        this.rootElement?.classList.remove('drag-over');
    }
    
    async handleDrop(e) {
        e.preventDefault();
        this.rootElement?.classList.remove('drag-over');
        
        const files = e.dataTransfer.files;
        if (files.length === 0) return;
        
        for (const file of files) {
            await this.uploadFile(file, this.currentPath);
        }
        
        this.refresh();
    }
    
    async handleDropOnFolder(e, folderPath) {
        const files = e.dataTransfer.files;
        if (files.length === 0) return;
        
        for (const file of files) {
            await this.uploadFile(file, folderPath);
        }
        
        // Refresh the folder
        this.refresh();
    }
    
    async uploadFile(file, targetPath) {
        try {
            await AppState.api.uploadFile(targetPath, file, this.currentProject);
            Notifications.success(t('workspace.uploaded', 'Uploaded: {name}', { name: file.name }));
            return true;
        } catch (error) {
            Notifications.error(t('workspace.uploadFailed', 'Failed to upload {name}: {error}', { name: file.name, error: error.message }));
            return false;
        }
    }
    
    navigateUp() {
        if (!this.currentPath || this.currentPath === '/') return;
        const parts = this.currentPath.split('/').filter(p => p);
        parts.pop();
        this.updateCurrentPath(parts.join('/') || '/');
        this.refresh();
    }
    
    showUploadDialog() {
        const input = document.createElement('input');
        input.type = 'file';
        input.multiple = true;
        input.onchange = async (e) => {
            let uploadedAny = false;
            for (const file of e.target.files) {
                uploadedAny = (await this.uploadFile(file, this.currentPath)) || uploadedAny;
            }
            if (uploadedAny) {
                await this.refresh();
            }
        };
        input.click();
    }
    
    // ============================================
    // Modals
    // ============================================
    
    showCreateModal(type) {
        this.createType = type;
        this.createPath = this.currentPath;
        
        const title = type === 'directory' ? t('workspace.createFolder', 'Create Folder') : t('workspace.createFile', 'Create File');
        const hint = type === 'directory' ? t('workspace.createFolder', 'Create Folder') : t('workspace.createFile', 'Create File');
        
        document.getElementById('create-modal-title').textContent = title;
        document.getElementById('create-modal-hint').textContent = hint;
        document.getElementById('create-item-name').value = '';
        
        this.createModal.classList.add('active');
        document.getElementById('create-item-name')?.focus();
    }
    
    hideCreateModal() {
        this.createModal.classList.remove('active');
        this.createType = null;
    }
    
    async handleCreate() {
        const name = document.getElementById('create-item-name')?.value.trim();
        if (!name) {
            Notifications.warning(t('workspace.enterName', 'Please enter a name'));
            return;
        }
        
        const path = this.createPath === '/' ? name : `${this.createPath}/${name}`;
        
        try {
            await AppState.api.createFileOrDirectory(path, this.createType, this.currentProject);
            Notifications.success(t('workspace.created', 'Created {type}: {name}', { type: this.createType, name }));
            this.hideCreateModal();
            this.refresh();
        } catch (error) {
            Notifications.error(t('workspace.createFailed', 'Failed to create {type}: {error}', { type: this.createType, error: error.message }));
        }
    }
    
    showDeleteModal(item) {
        this.deleteItem = item;
        document.getElementById('delete-file-name').textContent = item.name;
        
        const warning = item.type === 'directory' 
            ? 'This will delete the folder and all its contents.' 
            : 'This action cannot be undone.';
        document.getElementById('delete-file-warning').textContent = warning;
        
        this.deleteModal.classList.add('active');
    }
    
    hideDeleteModal() {
        this.deleteModal.classList.remove('active');
        this.deleteItem = null;
    }
    
    async handleDelete() {
        if (!this.deleteItem) return;
        const item = this.deleteItem;
        const itemPath = item.path;
        const itemName = item.name;
        
        try {
            const recursive = item.type === 'directory';
            await AppState.api.deleteItem(itemPath, recursive, this.currentProject);
            
            Notifications.success(t('workspace.deleted', 'Deleted: {name}', { name: itemName }));
            this.hideDeleteModal();
            
            // Close tab if open
            if (this.openFiles.has(itemPath)) {
                this.closeFileTab(itemPath);
            }
            this.refresh();
        } catch (error) {
            Notifications.error(t('workspace.deleteFailed', 'Failed to delete: {error}', { error: error.message }));
        }
    }
    
    showRenameModal(item) {
        this.renameItem = item;
        document.getElementById('rename-item-name').value = item.name;
        this.renameModal.classList.add('active');
        document.getElementById('rename-item-name')?.focus();
        document.getElementById('rename-item-name')?.select();
    }
    
    hideRenameModal() {
        this.renameModal.classList.remove('active');
        this.renameItem = null;
    }
    
    async handleRename() {
        if (!this.renameItem) return;
        
        const newName = document.getElementById('rename-item-name')?.value.trim();
        if (!newName) {
            Notifications.warning(t('workspace.enterName', 'Please enter a name'));
            return;
        }
        
        const oldPath = this.renameItem.path;
        const parentPath = oldPath.split('/').slice(0, -1).join('/') || '/';
        const newPath = parentPath === '/' ? newName : `${parentPath}/${newName}`;
        
        try {
            await AppState.api.renameItem(oldPath, newPath, this.currentProject);
            Notifications.success(t('workspace.renamedTo', 'Renamed to: {name}', { name: newName }));
            this.hideRenameModal();
            this.refresh();
            
            // Update open file tab if renamed file is open
            if (this.openFiles.has(oldPath)) {
                const file = this.openFiles.get(oldPath);
                this.openFiles.delete(oldPath);
                file.path = newPath;
                file.name = newName;
                this.openFiles.set(newPath, file);
                
                if (this.activeFile === oldPath) {
                    this.activeFile = newPath;
                }
                this.renderTabs();
            }
        } catch (error) {
            Notifications.error(t('workspace.renameFailed', 'Failed to rename: {error}', { error: error.message }));
        }
    }
    
    // ============================================
    // Keyboard Shortcuts
    // ============================================
    
    handleKeyDown(e) {
        // Only handle shortcuts when workspace is active
        if (AppState.currentView !== 'workspace') return;
        
        // Ctrl/Cmd + S: Save
        if ((e.ctrlKey || e.metaKey) && e.key === 's') {
            e.preventDefault();
            this.saveActiveFile();
        }
        
        // F5: Refresh
        if (e.key === 'F5') {
            e.preventDefault();
            this.refresh();
        }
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

    updateCurrentPath(path = '/') {
        this.currentPath = path || '/';
        const breadcrumb = document.getElementById('workspace-breadcrumb');
        if (breadcrumb) {
            breadcrumb.textContent = this.currentPath;
            breadcrumb.title = this.currentPath;
        }
    }
}

// Global instance
let WorkspaceViewInstance = null;

// Initialize when DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    WorkspaceViewInstance = new WorkspaceView();
});
