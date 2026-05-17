// ERP PROFESSIONAL CORE v2.0
const state = {
    currentView: 'dashboard',
    selectedProviderId: 1000,
    editingProviderId: null,
    providers: [
        { 
            id: 1000, name: 'Llantera Flores S.A. de C.V.', rfc: 'FOPR821112K67', status: 'Activo',
            address: 'Col. CAÑÓN SALADO, Tijuana, BC', zip: '22000', city: 'Tijuana', state: 'Baja California',
            email: 'pagos@flores.com', sales12m: 121405.95, balance: 56750.67, creditDays: 30, creditLimit: 200000,
            bank: 'BBVA México', clabe: '012180001234567890', accountingAccount: '201-01-001',
            activities: [
                { doc: 'OC-TIJ-2026-01', amount: 12524.67, date: '09-Apr-2026' },
                { doc: 'FACT-9928', amount: 36234.00, date: '09-Apr-2026' }
            ]
        },
        { 
            id: 1001, name: 'ADISES Importaciones', rfc: 'ADI091202U22', status: 'Activo',
            address: 'Calle 2da, Tijuana', zip: '22010', city: 'Tijuana', state: 'Baja California',
            email: 'ventas@adises.com', sales12m: 85000, balance: 12000, creditDays: 15, creditLimit: 50000,
            bank: 'Santander', clabe: '014180001234567890', accountingAccount: '201-01-002',
            activities: [] 
        }
    ],
    products: [
        { id: 1588, code: 'MIS-001', name: 'ACCESORIOS ADICIONALES A LA INSTALACION (VELCRO, CINCHOS)', type: 'Producto', unit: 'PZA', category: 'Instalación', inventory: 850, cost: 120 },
        { id: 6274, code: 'CFPE1WHY', name: 'Placa de Pared Vertical Ejecutiva - Puerto Mini-Com', type: 'Producto', unit: 'PZA', category: 'Herrajes', inventory: 120, cost: 350 },
        { id: 7001, code: 'PUC6004BU', name: 'Bobina de Cable UTP 305m Cat6 Azul', type: 'Producto', unit: 'PZA', category: 'Cableado', inventory: 15, cost: 3200 },
        { id: 8002, code: 'LIC-CDGS', name: 'CorelDRAW Graphics Suite 2025 Licencia Perpetua', type: 'Servicio', unit: 'SERV', category: 'Software', inventory: 0, cost: 8500 }
    ],
    purchaseOrders: [
        { id: 'OC-2026001', origin: 'Oportunidad', type: 'Run Rate', warehouse: 'RUN RATE', provider: 'CT INTERNACIONAL DEL NOROESTE', providerId: 1002, itemsCount: 11, date: '20-Abr-2026', status: 'APROBADA', total: 9135.78, comments: 'Stock inicial Q2', projectId: '', items: [] },
        { id: 'OC-2026002', origin: 'Oportunidad', type: 'Proyecto', warehouse: 'PROYECTOS TIJUANA', provider: 'Llantera Flores S.A. de C.V.', providerId: 1000, itemsCount: 4, date: '20-Abr-2026', status: 'PENDIENTE', total: 3013.75, comments: 'Proyecto BBVA', projectId: 'PRJ-001', items: [] },
        { id: 'OC-2026003', origin: 'Manual', type: 'Proyecto', warehouse: 'PROYECTOS TIJUANA', provider: 'SISTEMAS Y SERVICIOS', providerId: 1003, itemsCount: 2, date: '15-Abr-2026', status: 'BORRADOR', total: 308.37, comments: 'Urgente cableado', projectId: 'PRJ-002', items: [] }
    ],
    productHistory: {
        1588: {
            oc: [{ date: '10-Apr-2026', id: 'OC-2026-001', prov: 'ADISES', qty: 100, cost: 115 }],
            fact: [{ date: '12-Apr-2026', id: 'FACT-552', client: 'BBVA México', qty: 20, price: 250 }]
        },
        6274: {
            oc: [{ date: '15-Apr-2026', id: 'OC-2026-005', prov: 'Llantera Flores', qty: 50, cost: 340 }],
            fact: [{ date: '18-Apr-2026', id: 'FACT-601', client: 'Corporativo TI', qty: 5, price: 800 }]
        }
    },
    projects: [
        { id: 'PRJ-001', name: 'Instalación Corporativo BBVA', items: [
            { code: 'CFPE1WHY', qty: 24, cost: 310 },
            { code: 'PUC6004BU', qty: 2, cost: 2900 }
        ]},
        { id: 'PRJ-002', name: 'Mantenimiento Site DataCenter', items: [
            { code: 'MIS-001', qty: 50, cost: 110 }
        ]}
    ],
    actas: [
        { 
            folio: 'RH-ACADMVA-2026-001', date: '2026-04-10', empName: 'Armando Quintero Chavez', empRfc: 'QUCA921109FA0', 
            type: 'Faltas Injustificadas', city: 'Tijuana, B.C.', hechos: '11, 12 y 13 de Abril de 2026', 
            declaration: 'El trabajador manifiesta que tuvo problemas personales.', resolution: 'Amonestación por escrito',
            closingTime: '15:30', rep: 'Eduardo Rivera Torrijo', testigo1: 'Juan Perez', testigo2: 'Maria Lopez',
            status: 'COMPLETADA', pdf: null
        }
    ]
};

// INITIALIZATION
document.addEventListener('DOMContentLoaded', () => {
    console.log('ERP System v2.0 Online');
    loadState(); // Load persisted data first
    switchView('dashboard');
    setupEventListeners();
});

function saveState() {
    localStorage.setItem('erp_state_v2', JSON.stringify(state));
}

function loadState() {
    const saved = localStorage.getItem('erp_state_v2');
    if (saved) {
        try {
            const parsed = JSON.parse(saved);
            // Merge saved data into state
            Object.assign(state, parsed);
        } catch (e) {
            console.error("Error loading state:", e);
        }
    }
}

function setupEventListeners() {
    const rfcInput = document.getElementById('prov-rfc');
    if (rfcInput) {
        rfcInput.addEventListener('blur', () => validateRFC(rfcInput.value));
    }

    // Global click listener for autocomplete closure
    document.addEventListener('click', (e) => {
        const results = document.getElementById('po-search-results');
        if (results && !results.contains(e.target) && e.target.id !== 'po-smart-search') {
            results.classList.add('hidden');
        }
    });
}

// NAVIGATION
function switchView(viewId) {
    document.querySelectorAll('.view').forEach(v => v.classList.add('hidden'));
    const target = document.getElementById('view-' + viewId);
    if (target) target.classList.remove('hidden');

    const labels = {
        'dashboard': 'Dashboard',
        'compras-productos': 'Catálogo Maestro',
        'compras-proveedores': 'Directorio de Proveedores',
        'compras-proveedor-form': 'Gestión de Socio',
        'compras-ordenes': 'Ordenes de Compra',
        'compras-orden-form': 'Nueva Orden de Compra'
    };
    const breadcrumb = document.getElementById('breadcrumb');
    if (breadcrumb) breadcrumb.innerHTML = `<span class="root">Administración</span><span class="sep">/</span><span class="current">${labels[viewId] || viewId}</span>`;

    document.querySelectorAll('.nav-item, .submenu-item').forEach(i => i.classList.remove('active'));
    if (viewId === 'dashboard') document.getElementById('nav-dashboard').classList.add('active');
    if (viewId.startsWith('compras-producto')) document.getElementById('nav-productos').classList.add('active');
    if (viewId.startsWith('compras-proveedor')) document.getElementById('nav-proveedores').classList.add('active');
    if (viewId === 'compras-ordenes' || viewId === 'compras-orden-form') document.getElementById('nav-ordenes').classList.add('active');
    if (viewId.startsWith('hr-actas')) document.getElementById('nav-actas').classList.add('active');

    if (viewId === 'compras-productos') renderProductList();
    if (viewId === 'compras-proveedores') renderProviderList();
    if (viewId === 'compras-ordenes') renderPOList();
    if (viewId === 'hr-actas') renderActasList();
    if (viewId === 'logistica-inventarios') renderInventoryList();
}

function toggleSubmenu(id) {
    const el = document.getElementById(id);
    if (el) el.classList.toggle('hidden');
}

function toggleElement(id) {
    const el = document.getElementById(id);
    if (el) el.classList.toggle('show');
}

// PROVIDERS
function renderProviderList() {
    const body = document.getElementById('provider-list-body');
    if (!body) return;

    const query = document.getElementById('filter-prov-query')?.value.toLowerCase() || '';
    const filtered = state.providers.filter(p => p.name.toLowerCase().includes(query) || p.rfc.toLowerCase().includes(query));

    body.innerHTML = filtered.map(p => `
        <tr class="clickable-row ${state.selectedProviderId === p.id ? 'active' : ''}" onclick="selectProvider(${p.id})">
            <td>${p.id}</td>
            <td><span class="status-badge" style="background:${p.status === 'Activo' ? '#f0fdf4' : '#f1f5f9'}; color:${p.status === 'Activo' ? '#16a34a' : '#64748b'};">${p.status}</span></td>
            <td class="bold">${p.name}</td>
            <td>${p.rfc}</td>
            <td class="right">${formatCurrency(p.creditLimit || 0)}</td>
            <td>
                <div class="action-icons">
                    <button class="icon-btn" title="Editar" onclick="editProvider(${p.id}, event)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg></button>
                    <button class="icon-btn danger" title="Desactivar" onclick="toggleProviderStatus(${p.id}, event)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/></svg></button>
                </div>
            </td>
        </tr>
    `).join('');
    if (state.selectedProviderId) selectProvider(state.selectedProviderId, true);
}

function selectProvider(id, silent = false) {
    const p = state.providers.find(x => x.id === id);
    if (!p) return;
    state.selectedProviderId = id;
    document.getElementById('side-provider-name').textContent = p.name;
    document.getElementById('side-provider-sales').textContent = formatCurrency(p.sales12m);
    document.getElementById('side-provider-balance').textContent = formatCurrency(p.balance);
    document.getElementById('provider-activities').innerHTML = (p.activities || []).map(a => `
        <div class="activity-item-card"><div class="act-header"><span class="act-doc">${a.doc}</span><span class="act-amt">${formatCurrency(a.amount)}</span></div><div class="act-footer">${a.date}</div></div>
    `).join('') || '<div class="p-12 text-center" style="color:var(--text-muted); font-size:12px;">Sin actividad reciente</div>';
}

function validateRFC(rfc) {
    const rfcUpper = rfc.toUpperCase().trim();
    const regex = /^[A-Z&Ñ]{3,4}[0-9]{2}(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])[A-Z0-9]{2}[0-9A]$/;
    const msg = document.getElementById('rfc-validation-msg');
    
    if (!rfcUpper) {
        if(msg) msg.textContent = '';
        return false;
    }

    if (!regex.test(rfcUpper)) {
        if(msg) msg.textContent = 'RFC inválido (Formato SAT incorrecto)';
        return false;
    }

    const duplicate = state.providers.find(p => p.rfc === rfcUpper && p.id !== state.editingProviderId);
    if (duplicate) {
        if(msg) msg.textContent = 'Este RFC ya está registrado';
        return false;
    }

    if(msg) msg.textContent = '';
    return true;
}

function showProviderForm() {
    state.editingProviderId = null;
    resetProviderForm();
    document.getElementById('prov-form-title').textContent = 'Registro de Nuevo Proveedor';
    document.getElementById('prov-rfc').disabled = false;
    switchView('compras-proveedor-form');
}

function resetProviderForm() {
    const fields = ['name', 'rfc', 'address', 'zip', 'suburb', 'city', 'contact-name', 'phone', 'email', 'email-payments', 'website', 'credit-days', 'credit-limit', 'accounting-account', 'clabe'];
    fields.forEach(f => {
        const el = document.getElementById('prov-' + f);
        if (el) el.value = f === 'credit-days' || f === 'credit-limit' ? '0' : '';
    });
    document.getElementById('rfc-validation-msg').textContent = '';
}

function editProvider(id, e) {
    if (e) e.stopPropagation();
    const p = state.providers.find(x => x.id === id);
    if (!p) return;
    state.editingProviderId = id;
    
    document.getElementById('prov-form-title').textContent = 'Edición de Proveedor: ' + p.name;
    document.getElementById('prov-name').value = p.name;
    document.getElementById('prov-rfc').value = p.rfc;
    document.getElementById('prov-rfc').disabled = true; // RFC non-editable for existing
    
    document.getElementById('prov-address').value = p.address || '';
    document.getElementById('prov-zip').value = p.zip || '';
    document.getElementById('prov-city').value = p.city || '';
    document.getElementById('prov-email').value = p.email || '';
    document.getElementById('prov-credit-days').value = p.creditDays || 0;
    document.getElementById('prov-credit-limit').value = p.creditLimit || 0;
    document.getElementById('prov-accounting-account').value = p.accountingAccount || '';
    document.getElementById('prov-clabe').value = p.clabe || '';
    document.getElementById('prov-bank').value = p.bank || '';

    switchView('compras-proveedor-form');
}

function saveProvider() {
    const name = document.getElementById('prov-name').value;
    const rfc = document.getElementById('prov-rfc').value.toUpperCase();
    const acc = document.getElementById('prov-accounting-account').value;

    if (!name || !rfc || !acc) {
        showNotification('Nombre, RFC y Cuenta Contable son obligatorios', 'error');
        return;
    }

    if (!state.editingProviderId && !validateRFC(rfc)) {
        showNotification('Verifique el RFC e intente de nuevo', 'error');
        return;
    }

    if (state.editingProviderId) {
        const idx = state.providers.findIndex(p => p.id === state.editingProviderId);
        state.providers[idx] = { 
            ...state.providers[idx], 
            name, 
            address: document.getElementById('prov-address').value,
            creditDays: parseInt(document.getElementById('prov-credit-days').value),
            creditLimit: parseFloat(document.getElementById('prov-credit-limit').value),
            accountingAccount: acc,
            clabe: document.getElementById('prov-clabe').value,
            bank: document.getElementById('prov-bank').value
        };
        showNotification('Proveedor actualizado correctamente', 'success');
    } else {
        const newProv = {
            id: state.providers.length + 1000,
            name,
            rfc,
            status: 'Activo',
            sales12m: 0,
            balance: 0,
            creditDays: parseInt(document.getElementById('prov-credit-days').value),
            creditLimit: parseFloat(document.getElementById('prov-credit-limit').value),
            accountingAccount: acc,
            clabe: document.getElementById('prov-clabe').value,
            bank: document.getElementById('prov-bank').value,
            activities: []
        };
        state.providers.push(newProv);
        showNotification('Proveedor registrado exitosamente', 'success');
    }

    saveState();
    switchView('compras-proveedores');
}

function toggleProviderStatus(id, e) {
    if (e) e.stopPropagation();
    const p = state.providers.find(x => x.id === id);
    if (!p) return;

    if (p.balance > 0) {
        showNotification('No se puede desactivar: El proveedor tiene saldo pendiente', 'error');
        return;
    }

    p.status = p.status === 'Activo' ? 'Inactivo' : 'Activo';
    showNotification(`Proveedor ${p.status === 'Activo' ? 'Reactivado' : 'Desactivado'}`, 'info');
    renderProviderList();
}

function simulateExportProviders() {
    showNotification('Generando archivo Excel...', 'info');
    setTimeout(() => {
        showNotification('Catálogo exportado (2 registros)', 'success');
    }, 1500);
}

function showImportModal() {
    showNotification('Abriendo selector de archivos...', 'info');
}

function switchProviderTab(el, tabId) {
    document.querySelectorAll('#view-compras-proveedor-form .tab').forEach(t => t.classList.remove('active'));
    el.classList.add('active');
    document.querySelectorAll('#view-compras-proveedor-form .tab-content').forEach(c => c.classList.add('hidden'));
    document.getElementById('form-tab-' + tabId).classList.remove('hidden');
}

function simulatePDFParsing() {
    showNotification('Analizando Constancia SAT...', 'info');
    setTimeout(() => {
        document.getElementById('prov-name').value = 'SERVICIOS INDUSTRIALES DEL NORTE S.A.';
        document.getElementById('prov-rfc').value = 'SIN920301K32';
        document.getElementById('prov-type').value = 'MORAL';
        document.getElementById('prov-accounting-account').value = '201-01-005';
        showNotification('Datos extraídos del PDF', 'success');
        validateRFC('SIN920301K32');
    }, 1500);
}


// PRODUCTS
function renderProductList() {
    const body = document.getElementById('product-list-body');
    if (!body) return;

    const query = document.getElementById('filter-prod-query')?.value.toLowerCase() || '';
    const cat = document.getElementById('filter-prod-cat')?.value || '';
    const wh = document.getElementById('filter-prod-wh')?.value || '';

    const filtered = state.products.filter(p => 
        (p.code.toLowerCase().includes(query) || p.name.toLowerCase().includes(query)) &&
        (p.category === cat || !cat)
    );

    body.innerHTML = filtered.map(p => `
        <tr>
            <td>${p.id}</td>
            <td class="bold">${p.code}</td>
            <td>
                <div class="bold color-primary">${p.name}</div>
                <div style="font-size:10px; color:var(--text-muted);">${p.brand || 'N/A'}</div>
            </td>
            <td><span class="section-header-pill" style="font-size:9px; margin:0;">${p.category}</span></td>
            <td class="right bold" style="color: ${p.inventory > 0 ? 'var(--success)' : 'var(--danger)'}">${p.inventory}</td>
            <td class="right">${formatCurrency(p.cost)}</td>
            <td>
                <div class="action-icons">
                    <button class="icon-btn" title="Ver Trazabilidad" onclick="viewProductDetail(${p.id})"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg></button>
                    <button class="icon-btn" title="Editar" onclick="editProduct(${p.id})"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg></button>
                    <button class="icon-btn danger" title="Eliminar" onclick="deleteProduct(${p.id})"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg></button>
                </div>
            </td>
        </tr>
    `).join('');
}

function showProductForm() {
    state.editingProductId = null;
    document.getElementById('prod-form-title').textContent = 'Registro de Nuevo Producto';
    document.getElementById('prod-code').disabled = false;
    document.getElementById('prod-code').value = '';
    document.getElementById('prod-title').value = '';
    document.getElementById('prod-brand').value = '';
    document.getElementById('prod-desc').value = '';
    document.getElementById('prod-cfdi').value = '';
    document.getElementById('sat-desc-preview').textContent = '';
    document.getElementById('prod-cost').value = '';
    switchView('compras-producto-form');
}

function editProduct(id) {
    const p = state.products.find(x => x.id === id);
    if (!p) return;
    
    state.editingProductId = id;
    document.getElementById('prod-form-title').textContent = 'Edición de Producto: ' + p.code;
    
    // Disable SKU for edits per requirements
    const codeInput = document.getElementById('prod-code');
    codeInput.value = p.code;
    codeInput.disabled = true;
    
    document.getElementById('prod-title').value = p.name;
    document.getElementById('prod-brand').value = p.brand || '';
    document.getElementById('prod-desc').value = p.description || p.name;
    document.getElementById('prod-cfdi').value = p.cfdi || '';
    document.getElementById('prod-cost').value = p.cost;
    document.getElementById('prod-category').value = p.category;
    
    switchView('compras-producto-form');
}

function saveProduct() {
    const code = document.getElementById('prod-code').value;
    const title = document.getElementById('prod-title').value;
    const cost = parseFloat(document.getElementById('prod-cost').value);
    const cfdi = document.getElementById('prod-cfdi').value;
    
    if (!code || !title || isNaN(cost) || !cfdi) {
        showNotification('Faltan campos obligatorios (*)', 'error');
        return;
    }

    if (!state.editingProductId && state.products.some(p => p.code === code)) {
        showNotification('El código ya existe en el sistema', 'error');
        return;
    }

    if (state.editingProductId) {
        const idx = state.products.findIndex(p => p.id === state.editingProductId);
        state.products[idx] = { ...state.products[idx], name: title, cost: cost, cfdi: cfdi, brand: document.getElementById('prod-brand').value };
        showNotification('Producto actualizado correctamente', 'success');
    } else {
        const newProd = {
            id: Date.now(),
            code: code,
            name: title,
            category: document.getElementById('prod-category').value,
            cost: cost,
            inventory: 0,
            brand: document.getElementById('prod-brand').value,
            cfdi: cfdi
        };
        state.products.push(newProd);
        showNotification('Producto registrado exitosamente', 'success');
    }

    saveState();
    switchView('compras-productos');
}

function deleteProduct(id) {
    const p = state.products.find(x => x.id === id);
    if (!p) return;

    if (p.inventory > 0) {
        showNotification('No se puede eliminar: Existe inventario disponible', 'error');
        return;
    }

    if (confirm(`¿Está seguro de eliminar el producto ${p.code}?`)) {
        state.products = state.products.filter(x => x.id !== id);
        showNotification('Producto eliminado', 'success');
        renderProductList();
    }
}

function simulateSATLookup() {
    const cfdi = document.getElementById('prod-cfdi').value;
    if (!cfdi) {
        showNotification('Ingrese parte del código o descripción', 'info');
        return;
    }
    showNotification('Consultando API SAT...', 'info');
    setTimeout(() => {
        document.getElementById('prod-cfdi').value = '43211507';
        document.getElementById('sat-desc-preview').textContent = 'EQUIPO DE VIDEOCONFERENCIA';
        document.getElementById('prod-unit-sat').value = 'PZA';
    }, 1200);
}

// PRODUCT IMPORT (CSV)
function handleProductImport(event) {
    const file = event.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = function(e) {
        const text = e.target.result;
        const rows = parseCSV(text);
        
        if (rows.length < 2) {
            showNotification('El archivo CSV está vacío o no tiene el formato correcto', 'error');
            return;
        }

        const headers = rows[0];
        const dataRows = rows.slice(1);
        let added = 0;
        let updated = 0;

        dataRows.forEach(row => {
            if (row.length < 24) return; // Skip invalid rows

            const csvId = row[0]?.trim();
            const csvNo = parseInt(row[1]) || 0;
            const csvCode = row[2]?.trim();
            const csvTitle = row[3]?.trim();

            if (!csvCode || !csvTitle) return; // Skip rows without mandatory minimal data

            // Find existing product by ID or Code
            let existingIdx = state.products.findIndex(p => (p.id && p.id.toString() === csvId) || p.code === csvCode);

            const productData = {
                id: csvId || (existingIdx >= 0 ? state.products[existingIdx].id : generateUUID()),
                noProducto: csvNo || (existingIdx >= 0 ? state.products[existingIdx].noProducto : (state.products.length + 1)),
                code: csvCode,
                name: csvTitle,
                sku: row[4]?.trim(),
                leadTime: row[5]?.trim(),
                volume: row[6]?.trim(),
                weight: row[7]?.trim(),
                cost: parseFloat(row[8]) || 0,
                ivaType: row[9]?.trim(),
                currency: row[10]?.trim(),
                type: row[11]?.trim(),
                purchaseType: row[12]?.trim(),
                costingMethod: row[13]?.trim(),
                ieps: row[14]?.trim(),
                iepsType: row[15]?.trim(),
                unit: row[16]?.trim(),
                cat1: row[17]?.trim(),
                cat2: row[18]?.trim(),
                cat3: row[19]?.trim(),
                category: row[17]?.trim() || 'General', // Map Cat1 to our category field
                description: row[20]?.trim(),
                autoProduction: row[21]?.trim(),
                cfdi: row[22]?.trim(),
                unitCfdi: row[23]?.trim(),
                inventory: existingIdx >= 0 ? state.products[existingIdx].inventory : 0 // Preserve inventory
            };

            if (existingIdx >= 0) {
                state.products[existingIdx] = productData;
                updated++;
            } else {
                state.products.push(productData);
                added++;
            }
        });

        renderProductList();
        saveState();
        showNotification(`Importación finalizada: ${added} agregados, ${updated} actualizados`, 'success');
        event.target.value = ''; // Reset input
    };
    reader.readAsText(file);
}

function exportProductCSV() {
    const headers = ["ID", "No Producto", "Codigo", "Titulo", "SKU", "Tiempo de surtido", "Volumen", "Peso", "Costo", "Tipo de IVA.", "Moneda", "Tipo", "Tipo de Compra", "Costeo", "IEPS", "Tipo de IEPS", "Unidad de Medida", "Categoria 1", "Categoria 2", "Categoria 3", "Descripcion", "Produccion automatizada", "Clave CFDI", "Unidad CFDI"];
    
    let csvContent = headers.join(",") + "\n";
    
    state.products.forEach(p => {
        const row = [
            p.id || "",
            p.noProducto || "",
            p.code || "",
            `"${(p.name || "").replace(/"/g, '""')}"`,
            p.sku || "",
            p.leadTime || "0",
            p.volume || "0",
            p.weight || "0",
            p.cost || "0",
            p.ivaType || "16%",
            p.currency || "MXN",
            p.type || "0",
            p.purchaseType || "0",
            p.costingMethod || "0",
            p.ieps || "0",
            p.iepsType || "Tasa",
            p.unit || "PZA",
            p.cat1 || p.category || "",
            p.cat2 || "",
            p.cat3 || "",
            `"${(p.description || "").replace(/"/g, '""')}"`,
            p.autoProduction || "No",
            p.cfdi || "",
            p.unitCfdi || ""
        ];
        csvContent += row.join(",") + "\n";
    });

    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement("a");
    const url = URL.createObjectURL(blob);
    link.setAttribute("href", url);
    link.setAttribute("download", "Catalogo_Productos.csv");
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    showNotification('Catálogo exportado correctamente', 'success');
}

function parseCSV(text) {
    const result = [];
    let row = [];
    let col = "";
    let inQuotes = false;

    for (let i = 0; i < text.length; i++) {
        const char = text[i];
        const nextChar = text[i + 1];

        if (char === '"' && inQuotes && nextChar === '"') {
            col += '"';
            i++;
        } else if (char === '"') {
            inQuotes = !inQuotes;
        } else if (char === ',' && !inQuotes) {
            row.push(col);
            col = "";
        } else if (char === '\n' && !inQuotes) {
            row.push(col);
            result.push(row);
            row = [];
            col = "";
        } else if (char === '\r' && !inQuotes) {
            // skip
        } else {
            col += char;
        }
    }
    if (row.length > 0 || col !== "") {
        row.push(col);
        result.push(row);
    }
    return result;
}

function generateUUID() {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
        var r = Math.random() * 16 | 0, v = c == 'x' ? r : (r & 0x3 | 0x8);
        return v.toString(16);
    });
}

// PURCHASE ORDERS
function renderPOList() {
    const body = document.getElementById('po-list-body');
    if (!body) return;

    const filterNum = document.getElementById('filter-po-num')?.value.toLowerCase() || '';
    const filterProv = document.getElementById('filter-po-prov')?.value.toLowerCase() || '';
    const filterKey = document.getElementById('filter-po-key')?.value.toLowerCase() || '';
    const filterWh = document.getElementById('filter-po-wh')?.value || '';
    const filterStatus = document.getElementById('filter-po-status')?.value || '';
    const filterPrj = document.getElementById('filter-po-project')?.value || '';

    const filtered = state.purchaseOrders.filter(o => {
        return (o.id.toLowerCase().includes(filterNum)) &&
               ((o.provider && o.provider.toLowerCase().includes(filterProv)) || !filterProv) &&
               ((o.comments && o.comments.toLowerCase().includes(filterKey)) || !filterKey) &&
               (o.warehouse === filterWh || !filterWh) &&
               (o.status === filterStatus || !filterStatus) &&
               (o.projectId === filterPrj || !filterPrj);
    });

    body.innerHTML = filtered.map(o => `
        <tr class="clickable-row">
            <td><input type="checkbox"></td>
            <td class="bold color-primary" onclick="editPO('${o.id}')">${o.id}</td>
            <td>
                <div style="font-size:11px; font-weight:700;">${o.origin || 'Manual'}</div>
                <div style="font-size:10px; color:var(--text-muted);">${o.type || 'N/A'}</div>
            </td>
            <td>${o.provider || 'S/P'}</td>
            <td>${o.date}</td>
            <td><span class="badge-po ${o.status.toLowerCase().replace(/ /g, '-')}">${o.status}</span></td>
            <td class="right bold">${formatCurrency(o.total)}</td>
            <td>
                <div class="action-icons">
                    <button class="icon-btn" title="Ver Detalle" onclick="editPO('${o.id}')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/></svg></button>
                    ${o.status === 'BORRADOR' ? `<button class="icon-btn" title="Editar" onclick="editPO('${o.id}')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg></button>` : ''}
                    <button class="icon-btn" title="Clonar" onclick="clonePO('${o.id}')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg></button>
                    <button class="icon-btn danger" title="Eliminar" onclick="deletePO('${o.id}')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg></button>
                </div>
            </td>
        </tr>
    `).join('');
}

function showPOForm(existingId = null) {
    state.editingPOId = existingId;
    switchView('compras-orden-form');
    
    // Fill provider dropdown
    const sel = document.getElementById('po-provider-select');
    sel.innerHTML = '<option value="">--- Seleccione Proveedor ---</option>' + state.providers.map(p => `<option value="${p.id}">${p.name}</option>`).join('');
    
    const fields = ['origin', 'type', 'opp-id', 'project-select', 'provider-select', 'warehouse', 'currency', 'credit-days-form', 'comments', 'tc'];
    
    if (existingId) {
        const o = state.purchaseOrders.find(x => x.id === existingId);
        if (!o) return;
        
        document.getElementById('po-origin').value = o.origin || 'Manual';
        document.getElementById('po-type').value = o.type || 'Proyecto';
        document.getElementById('po-opp-id').value = o.opportunityId || '';
        document.getElementById('po-project-select').value = o.projectId || '';
        document.getElementById('po-provider-select').value = o.providerId || '';
        document.getElementById('po-warehouse').value = o.warehouse || '';
        document.getElementById('po-currency').value = o.currency || 'MXN';
        document.getElementById('po-prov-rfc').value = o.providerRfc || '';
        document.getElementById('po-credit-days-form').value = o.creditDays || 0;
        document.getElementById('po-comments').value = o.comments || '';
        document.getElementById('po-status-display').value = o.status;
        document.getElementById('po-folio-display').value = o.id;
        document.getElementById('po-tc').value = o.tc || 17.10;

        // Render items
        const tbody = document.getElementById('po-items-body');
        tbody.innerHTML = '';
        o.items.forEach(item => {
            addPOItemToUI(item.code, item.name, item.unit, item.qty, item.cost, item.iva, o.status !== 'BORRADOR');
        });

        // Locking logic
        const isBorrador = o.status === 'BORRADOR';
        fields.forEach(f => {
            const el = document.getElementById('po-' + f);
            if (el) el.disabled = !isBorrador;
        });
        document.getElementById('po-smart-search').disabled = !isBorrador;
        
        // Actions
        document.getElementById('btn-save-po').classList.toggle('hidden', !isBorrador);
        document.getElementById('btn-submit-po').classList.toggle('hidden', !isBorrador);
        document.getElementById('approval-actions').classList.toggle('hidden', o.status !== 'PENDIENTE');
        
    } else {
        // New PO reset
        fields.forEach(f => {
            const el = document.getElementById('po-' + f);
            if (el) el.value = f === 'credit-days-form' ? '0' : (f === 'tc' ? '17.10' : '');
        });
        document.getElementById('po-origin').value = 'Oportunidad';
        document.getElementById('po-type').value = 'Proyecto';
        document.getElementById('po-currency').value = 'MXN';
        document.getElementById('po-status-display').value = 'BORRADOR';
        document.getElementById('po-folio-display').value = 'AUTOGENERADO';
        document.getElementById('po-prov-rfc').value = '';
        document.getElementById('po-items-body').innerHTML = '';
        
        // Unlock all
        fields.forEach(f => {
            const el = document.getElementById('po-' + f);
            if (el) el.disabled = false;
        });
        document.getElementById('po-smart-search').disabled = false;
        document.getElementById('btn-save-po').classList.remove('hidden');
        document.getElementById('btn-submit-po').classList.remove('hidden');
        document.getElementById('approval-actions').classList.add('hidden');
    }
    
    calculatePOTotals();
}

function handlePOOriginChange() {
    const origin = document.getElementById('po-origin').value;
    const oppId = document.getElementById('po-opp-id');
    if (origin === 'Oportunidad') {
        oppId.placeholder = 'Ej: OPP-102 (Requerido)';
    } else {
        oppId.placeholder = 'Ej: Ref Manual 001';
    }
}

function handlePOTypeChange() {
    const type = document.getElementById('po-type').value;
    const prj = document.getElementById('po-project-select');
    if (type === 'Proyecto') {
        prj.disabled = false;
        prj.style.opacity = '1';
    } else {
        prj.disabled = true;
        prj.style.opacity = '0.5';
        prj.value = '';
    }
}

function handlePOProviderChange(id) {
    const p = state.providers.find(x => x.id == id);
    if (p) {
        document.getElementById('po-prov-rfc').value = p.rfc || '';
        document.getElementById('po-credit-days-form').value = p.creditDays || 0;
    }
}

function addPOItem(manualProd = null, manualQty = 1, manualCost = null) {
    const status = document.getElementById('po-status-display').value;
    if (status !== 'BORRADOR') return;

    const input = document.getElementById('po-smart-search');
    let p;
    
    if (manualProd) {
        p = manualProd;
    } else {
        const query = input.value.toUpperCase();
        if (!query) return;
        p = state.products.find(x => x.code.includes(query) || x.name.includes(query));
        if (!p) {
            showNotification('Producto no encontrado en catálogo', 'error');
            return;
        }
    }
    
    addPOItemToUI(p.code, p.name, p.unit || 'PZA', manualQty, manualCost !== null ? manualCost : p.cost, 0.08);
    if (!manualProd) input.value = '';
}

function addPOItemToUI(code, name, unit, qty, cost, iva, locked = false) {
    const tbody = document.getElementById('po-items-body');
    const tr = document.createElement('tr');
    tr.innerHTML = `
        <td>
            <div style="font-weight:700; color:var(--primary);">${code}</div>
            <div style="font-size:11px; color:var(--text-muted);">${name}</div>
        </td>
        <td class="right"><span style="font-size:11px; color:#94a3b8; font-weight:700;">${unit}</span></td>
        <td><input type="number" class="qty" value="${qty}" oninput="calculatePOTotals()" ${locked ? 'disabled' : ''} style="width:100%; text-align:right; font-weight:700;"></td>
        <td><input type="number" class="cost" value="${cost}" oninput="calculatePOTotals()" ${locked ? 'disabled' : ''} style="width:100%; text-align:right; font-weight:700;"></td>
        <td>
            <select class="iva" onchange="calculatePOTotals()" ${locked ? 'disabled' : ''} style="width:100%;">
                <option value="0.16" ${iva === 0.16 ? 'selected' : ''}>16%</option>
                <option value="0.08" ${iva === 0.08 ? 'selected' : ''}>8%</option>
                <option value="0" ${iva === 0 ? 'selected' : ''}>0%</option>
            </select>
        </td>
        <td class="right bold row-total">${formatCurrency(cost * qty * (1 + iva))}</td>
        <td>${!locked ? `<button class="btn-icon" onclick="this.parentElement.parentElement.remove(); calculatePOTotals()">×</button>` : ''}</td>
    `;
    tbody.appendChild(tr);
    calculatePOTotals();
}

function showPOSearchResults(query) {
    const resultsContainer = document.getElementById('po-search-results');
    if (!query || query.length < 2) {
        resultsContainer.classList.add('hidden');
        return;
    }

    const q = query.toLowerCase();
    const filtered = state.products.filter(p => 
        (p.code && p.code.toLowerCase().includes(q)) || 
        (p.name && p.name.toLowerCase().includes(q))
    ).slice(0, 10); // Limit to top 10 results

    if (filtered.length === 0) {
        resultsContainer.classList.add('hidden');
        return;
    }

    resultsContainer.innerHTML = filtered.map(p => `
        <div class="autocomplete-item" onclick="selectPOProduct('${p.id}')">
            <span class="code">${p.code}</span>
            <span class="name">${p.name}</span>
            <span class="stock">${p.inventory} ${p.unit || 'PZA'}</span>
        </div>
    `).join('');
    resultsContainer.classList.remove('hidden');
}

function handleProjectSelection(projectId) {
    if (!projectId) return;
    const project = state.projects.find(p => p.id === projectId);
    if (!project) return;

    showNotification(`Cargando volumetría del proyecto: ${project.name}`, 'info');
    document.getElementById('po-items-body').innerHTML = '';
    
    project.items.forEach(item => {
        const prod = state.products.find(p => p.code === item.code);
        if (prod) {
            addPOItemToUI(prod.code, prod.name, prod.unit || 'PZA', item.qty, item.cost, 0.08);
        }
    });
}

function selectPOProduct(id) {
    const p = state.products.find(x => x.id.toString() === id.toString());
    if (p) {
        addPOItem(p);
        document.getElementById('po-smart-search').value = '';
        document.getElementById('po-search-results').classList.add('hidden');
    }
}

// INVENTORY LOGIC
function renderInventoryList() {
    const body = document.getElementById('inventory-list-body');
    if (!body) return;

    const query = document.getElementById('inv-search-input')?.value.toLowerCase() || '';
    const filtered = state.products.filter(p => 
        (p.code && p.code.toLowerCase().includes(query)) || 
        (p.name && p.name.toLowerCase().includes(query))
    );

    body.innerHTML = filtered.map(p => {
        const inventory = p.inventory || 0;
        const cost = p.cost || 0;
        return `
            <tr>
                <td class="bold">${p.code}</td>
                <td>
                    <div class="bold color-primary">${p.name}</div>
                    <div style="font-size:10px; color:var(--text-muted);">${p.category}</div>
                </td>
                <td>${p.unit || 'PZA'}</td>
                <td class="right bold" style="color: ${inventory > 0 ? 'var(--success)' : 'var(--danger)'}">${inventory}</td>
                <td class="right">${formatCurrency(cost)}</td>
                <td class="right bold">${formatCurrency(inventory * cost)}</td>
                <td>
                    <div class="action-icons">
                        <button class="icon-btn" title="Movimientos" onclick="showNotification('Consultando Kárdex...', 'info')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg></button>
                    </div>
                </td>
            </tr>
        `;
    }).join('');
}

function showInvSearchResults(query) {
    const resultsContainer = document.getElementById('inv-search-results');
    if (!query || query.length < 2) {
        resultsContainer.classList.add('hidden');
        renderInventoryList(); // Show all if empty
        return;
    }

    const q = query.toLowerCase();
    const filtered = state.products.filter(p => 
        (p.code && p.code.toLowerCase().includes(q)) || 
        (p.name && p.name.toLowerCase().includes(q))
    ).slice(0, 10);

    if (filtered.length === 0) {
        resultsContainer.classList.add('hidden');
        return;
    }

    resultsContainer.innerHTML = filtered.map(p => `
        <div class="autocomplete-item" onclick="selectInvProduct('${p.id}')">
            <span class="code">${p.code}</span>
            <span class="name">${p.name}</span>
            <span class="stock">${p.inventory} ${p.unit || 'PZA'}</span>
        </div>
    `).join('');
    resultsContainer.classList.remove('hidden');
}

function selectInvProduct(id) {
    const p = state.products.find(x => x.id.toString() === id.toString());
    if (p) {
        document.getElementById('inv-search-input').value = p.code;
        document.getElementById('inv-search-results').classList.add('hidden');
        renderInventoryList(); // Filter list by this product
    }
}

function exportInventoryReport() {
    showNotification('Generando reporte de existencias...', 'info');
    setTimeout(() => showNotification('Reporte descargado', 'success'), 1500);
}

function calculatePOTotals() {
    let sub = 0;
    let iva = 0;
    document.querySelectorAll('#po-items-body tr').forEach(tr => {
        const q = parseFloat(tr.querySelector('.qty').value) || 0;
        const c = parseFloat(tr.querySelector('.cost').value) || 0;
        const i = parseFloat(tr.querySelector('.iva').value) || 0;
        const imp = q * c;
        const rowIva = imp * i;
        tr.querySelector('.row-total').textContent = formatCurrency(imp + rowIva);
        sub += imp;
        iva += rowIva;
    });
    document.getElementById('po-subtotal').textContent = formatCurrency(sub);
    document.getElementById('po-iva-total').textContent = formatCurrency(iva);
    document.getElementById('po-grand-total').textContent = formatCurrency(sub + iva);
}

function savePO(targetStatus) {
    const origin = document.getElementById('po-origin').value;
    const type = document.getElementById('po-type').value;
    const provId = document.getElementById('po-provider-select').value;
    const prjId = document.getElementById('po-project-select').value;
    const itemsRows = document.querySelectorAll('#po-items-body tr');

    if (!provId || itemsRows.length === 0) {
        showNotification('Proveedor y al menos una partida son obligatorios', 'error');
        return;
    }

    if (type === 'Proyecto' && prjId && !checkBudget()) {
        showNotification('La orden excede el presupuesto volumétrico aprobado', 'error');
        return;
    }

    const items = Array.from(itemsRows).map(tr => {
        const code = tr.querySelector('div:first-child').textContent;
        const name = tr.querySelector('div:nth-child(2)').textContent;
        const unit = tr.querySelector('td:nth-child(2) span').textContent;
        return {
            code,
            name,
            unit,
            qty: parseFloat(tr.querySelector('.qty').value),
            cost: parseFloat(tr.querySelector('.cost').value),
            iva: parseFloat(tr.querySelector('.iva').value)
        };
    });

    const subtotal = parseFloat(document.getElementById('po-subtotal').textContent.replace(/[^0-9.-]+/g,""));
    const total = parseFloat(document.getElementById('po-grand-total').textContent.replace(/[^0-9.-]+/g,""));

    if (state.editingPOId) {
        const idx = state.purchaseOrders.findIndex(o => o.id === state.editingPOId);
        state.purchaseOrders[idx] = {
            ...state.purchaseOrders[idx],
            origin, type, providerId: provId, provider: document.getElementById('po-provider-select').options[document.getElementById('po-provider-select').selectedIndex].text,
            projectId: prjId, opportunityId: document.getElementById('po-opp-id').value,
            warehouse: document.getElementById('po-warehouse').value,
            currency: document.getElementById('po-currency').value,
            creditDays: parseInt(document.getElementById('po-credit-days-form').value),
            items, subtotal, total, status: targetStatus,
            date: new Date().toLocaleDateString()
        };
    } else {
        const newPO = {
            id: 'OC-' + (2026000 + state.purchaseOrders.length + 1),
            origin, type, providerId: provId, provider: document.getElementById('po-provider-select').options[document.getElementById('po-provider-select').selectedIndex].text,
            providerRfc: document.getElementById('po-prov-rfc').value,
            projectId: prjId, opportunityId: document.getElementById('po-opp-id').value,
            warehouse: document.getElementById('po-warehouse').value,
            currency: document.getElementById('po-currency').value,
            creditDays: parseInt(document.getElementById('po-credit-days-form').value),
            items, subtotal, total, status: targetStatus,
            date: new Date().toLocaleDateString(),
            tc: parseFloat(document.getElementById('po-tc').value)
        };
        state.purchaseOrders.push(newPO);
    }

    saveState();
    showNotification(`Orden guardada como ${targetStatus}`, 'success');
    switchView('compras-ordenes');
    renderPOList();
}

function checkBudget() {
    // Simulated budget check against "volumetria"
    // In a real app, this would compare state.projects[prjId].budget vs sum of POs
    return true; // Placeholder: allowing for now
}

function approvePO() {
    if (!state.editingPOId) return;
    const idx = state.purchaseOrders.findIndex(o => o.id === state.editingPOId);
    state.purchaseOrders[idx].status = 'APROBADA';
    saveState();
    showNotification('Orden de Compra APROBADA por Finanzas', 'success');
    switchView('compras-ordenes');
    renderPOList();
}

function rejectPO() {
    if (!state.editingPOId) return;
    const reason = prompt("Motivo del rechazo:");
    if (reason === null) return;
    const idx = state.purchaseOrders.findIndex(o => o.id === state.editingPOId);
    state.purchaseOrders[idx].status = 'CANCELADA';
    state.purchaseOrders[idx].comments += `\nRechazo: ${reason}`;
    saveState();
    showNotification('Orden RECHAZADA', 'info');
    switchView('compras-ordenes');
    renderPOList();
}

function editPO(id) {
    showPOForm(id);
}

// UTILS
function formatCurrency(v) { return new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN' }).format(v); }

function showNotification(m, t) {
    const toast = document.createElement('div');
    toast.className = 'toast';
    toast.style.cssText = `position:fixed; bottom:24px; right:24px; background:#1e293b; color:white; padding:16px 24px; border-radius:12px; z-index:9999; box-shadow:0 20px 25px -5px rgba(0,0,0,0.1); border-left:4px solid ${t === 'error' ? '#ef4444' : '#3b82f6'}; font-size:14px; font-weight:600;`;
    toast.textContent = m;
    document.body.appendChild(toast);
    setTimeout(() => toast.remove(), 4000);
}

// --- HR ACTAS LOGIC ---
function renderActasList() {
    const body = document.getElementById('acta-list-body');
    if (!body) return;

    const filterEmp = document.getElementById('filter-acta-emp')?.value.toLowerCase() || '';
    const filterType = document.getElementById('filter-acta-type')?.value || '';
    const filterDate = document.getElementById('filter-acta-date')?.value || '';

    const filtered = state.actas.filter(a => 
        a.empName.toLowerCase().includes(filterEmp) &&
        (a.type === filterType || !filterType) &&
        (a.date >= filterDate || !filterDate)
    );

    body.innerHTML = filtered.map(a => `
        <tr class="clickable-row" onclick="editActa('${a.folio}')">
            <td class="bold color-primary">${a.folio}</td>
            <td>${a.date}</td>
            <td class="bold">${a.empName}</td>
            <td><span class="badge-po" style="background:#f1f5f9; color:#475569; font-size:9px;">${a.type.toUpperCase()}</span></td>
            <td><span class="badge-po ${a.status.toLowerCase()}">${a.status}</span></td>
            <td>
                ${a.pdf ? `<a href="#" class="pdf-link" onclick="event.stopPropagation(); showNotification('Abriendo PDF...', 'info')"><svg style="width:14px; height:14px;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg> Ver PDF</a>` : '<span style="color:#94a3b8; font-size:11px;">Pendiente</span>'}
            </td>
            <td>
                <div class="action-icons">
                    <button class="icon-btn" title="Imprimir" onclick="event.stopPropagation(); printActa('${a.folio}')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg></button>
                    <button class="icon-btn" title="Editar" onclick="event.stopPropagation(); editActa('${a.folio}')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg></button>
                </div>
            </td>
        </tr>
    `).join('');
}

function showActaForm() {
    state.editingActaFolio = null;
    const nextNum = state.actas.length + 1;
    const folio = `RH-ACADMVA-2026-${String(nextNum).padStart(3, '0')}`;
    
    document.getElementById('acta-form-title').textContent = 'Generar Acta Administrativa';
    document.getElementById('acta-folio').value = folio;
    document.getElementById('acta-emp-name').value = '';
    document.getElementById('acta-emp-rfc').value = '';
    document.getElementById('acta-company').value = 'IAMET';
    document.getElementById('acta-date').value = new Date().toISOString().split('T')[0];
    document.getElementById('acta-hechos').value = '';
    document.getElementById('acta-declaration').value = '';
    document.getElementById('acta-resolution').value = '';
    document.getElementById('acta-closing-time').value = '17:00';
    document.getElementById('acta-testigo1').value = '';
    document.getElementById('acta-testigo2').value = '';
    document.getElementById('acta-pdf-label').textContent = 'Haga clic o arrastre para subir el PDF firmado...';
    document.getElementById('acta-pdf-preview').innerHTML = 'Sin archivo seleccionado';
    document.getElementById('acta-pdf-upload').value = '';
    
    switchView('hr-acta-form');
}

function editActa(folio) {
    const a = state.actas.find(x => x.folio === folio);
    if (!a) return;

    state.editingActaFolio = folio;
    document.getElementById('acta-form-title').textContent = 'Editar Acta: ' + folio;
    document.getElementById('acta-folio').value = a.folio;
    document.getElementById('acta-emp-name').value = a.empName;
    document.getElementById('acta-emp-rfc').value = a.empRfc;
    document.getElementById('acta-date').value = a.date;
    document.getElementById('acta-hechos').value = a.hechos;
    document.getElementById('acta-declaration').value = a.declaration;
    document.getElementById('acta-resolution').value = a.resolution;
    document.getElementById('acta-closing-time').value = a.closingTime;
    document.getElementById('acta-testigo1').value = a.testigo1;
    document.getElementById('acta-testigo2').value = a.testigo2;
    document.getElementById('acta-type').value = a.type;
    document.getElementById('acta-company').value = a.company || 'IAMET';
    
    if (a.pdf) {
        document.getElementById('acta-pdf-label').textContent = 'PDF Cargado: ' + a.pdf;
        document.getElementById('acta-pdf-preview').innerHTML = `<div style="text-align:center;"><svg style="width:32px; height:32px; color:var(--success); margin-bottom:8px;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg><br><b>${a.pdf}</b></div>`;
    } else {
        document.getElementById('acta-pdf-preview').innerHTML = 'Sin archivo seleccionado';
    }

    switchView('hr-acta-form');
}

function saveActa(status = 'Completada') {
    const folio = document.getElementById('acta-folio').value;
    const empName = document.getElementById('acta-emp-name').value;
    const empRfc = document.getElementById('acta-emp-rfc').value;
    const hechos = document.getElementById('acta-hechos').value;
    const resolution = document.getElementById('acta-resolution').value;

    if (status === 'Completada' && (!empName || !empRfc || !hechos || !resolution)) {
        showNotification('Complete los campos obligatorios (*) para finalizar', 'error');
        return;
    }

    const fileInput = document.getElementById('acta-pdf-upload');
    const pdfName = fileInput.files[0] ? fileInput.files[0].name : (state.editingActaFolio ? state.actas.find(x => x.folio === folio).pdf : null);

    const actaData = {
        folio,
        empName,
        empRfc,
        company: document.getElementById('acta-company').value,
        date: document.getElementById('acta-date').value,
        type: document.getElementById('acta-type').value,
        city: document.getElementById('acta-city').value,
        hechos,
        declaration: document.getElementById('acta-declaration').value,
        resolution,
        closingTime: document.getElementById('acta-closing-time').value,
        rep: document.getElementById('acta-rep').value,
        testigo1: document.getElementById('acta-testigo1').value,
        testigo2: document.getElementById('acta-testigo2').value,
        status: status,
        pdf: pdfName
    };

    if (state.editingActaFolio) {
        const idx = state.actas.findIndex(x => x.folio === state.editingActaFolio);
        state.actas[idx] = actaData;
        showNotification(status === 'Borrador' ? 'Borrador actualizado' : 'Acta finalizada y guardada', 'success');
    } else {
        state.actas.push(actaData);
        showNotification(status === 'Borrador' ? 'Borrador guardado' : 'Acta guardada exitosamente', 'success');
    }

    switchView('hr-actas');
}

function printActa(folio = null) {
    let data;
    if (folio) {
        data = state.actas.find(x => x.folio === folio);
    } else {
        // From form
        data = {
            folio: document.getElementById('acta-folio').value,
            empName: document.getElementById('acta-emp-name').value,
            empRfc: document.getElementById('acta-emp-rfc').value,
            company: document.getElementById('acta-company').value,
            date: document.getElementById('acta-date').value,
            type: document.getElementById('acta-type').value,
            city: document.getElementById('acta-city').value,
            hechos: document.getElementById('acta-hechos').value,
            declaration: document.getElementById('acta-declaration').value,
            resolution: document.getElementById('acta-resolution').value,
            closingTime: document.getElementById('acta-closing-time').value,
            rep: document.getElementById('acta-rep').value,
            testigo1: document.getElementById('acta-testigo1').value,
            testigo2: document.getElementById('acta-testigo2').value
        };
    }

    if (!data || !data.empName) {
        showNotification('Complete los datos o seleccione un acta válida antes de imprimir', 'error');
        return;
    }

    // Populate print template
    document.getElementById('p-logo').textContent = data.company;
    document.getElementById('p-company-name').textContent = data.company;
    document.getElementById('p-folio').textContent = data.folio;
    document.getElementById('p-city').textContent = data.city;
    document.getElementById('p-rep').textContent = data.rep;
    document.getElementById('p-rep-sign').textContent = data.rep;
    document.getElementById('p-emp-name').textContent = data.empName;
    document.getElementById('p-emp-name-2').textContent = data.empName;
    document.getElementById('p-emp-sign').textContent = data.empName;
    document.getElementById('p-emp-rfc').textContent = data.empRfc;
    document.getElementById('p-hechos').textContent = data.hechos;
    document.getElementById('p-declaration').textContent = data.declaration || '_________________________________________________________________________________________________';
    document.getElementById('p-resolution').textContent = data.resolution;
    document.getElementById('p-time').textContent = data.closingTime;
    document.getElementById('p-date').textContent = data.date;
    document.getElementById('p-testigo1').textContent = data.testigo1 || '_____________________';
    document.getElementById('p-testigo2').textContent = data.testigo2 || '_____________________';

    window.print();
}

// PDF Upload Preview
document.addEventListener('change', (e) => {
    if (e.target.id === 'acta-pdf-upload') {
        const file = e.target.files[0];
        if (file) {
            document.getElementById('acta-pdf-label').textContent = 'Archivo seleccionado: ' + file.name;
            document.getElementById('acta-pdf-preview').innerHTML = `<div style="text-align:center;"><svg style="width:32px; height:32px; color:var(--accent); margin-bottom:8px;" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg><br><b>${file.name}</b><br><span style="font-size:11px; color:var(--text-muted);">Listo para guardar</span></div>`;
            showNotification('PDF cargado. Recuerde guardar los cambios.', 'info');
        }
    }
});
