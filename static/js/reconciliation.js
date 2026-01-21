function formatNumber(num) {
    return num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

document.addEventListener('DOMContentLoaded', () => {
    const confirmerBalanceEl = document.getElementById('confirmerBalance');
    const auditeeBalanceEl = document.getElementById('auditeeBalance');

    const confirmerBalance = parseFloat(confirmerBalanceEl.textContent.replace(/,/g, '')) || 0;
    const auditeeBalance = parseFloat(auditeeBalanceEl.textContent.replace(/,/g, '')) || 0;

    confirmerBalanceEl.textContent = formatNumber(confirmerBalance);
    auditeeBalanceEl.textContent = formatNumber(auditeeBalance);

    let addRows = [];
    let lessRows = [];
    let generalRemark = '';
    let currentRow = null;

    function calculateTotals() {
        let totalAdd = addRows.reduce((sum, row) => sum + (parseFloat(row.amount) || 0), 0);
        let totalLess = lessRows.reduce((sum, row) => sum + (parseFloat(row.amount) || 0), 0);

        let reconciledBalance = confirmerBalance + totalAdd - totalLess;
        let unreconciledDiff = Math.abs(auditeeBalance - reconciledBalance);

        document.getElementById('totalAdditions').textContent = formatNumber(totalAdd);
        document.getElementById('totalSubtractions').textContent = formatNumber(totalLess);
        document.getElementById('reconciledBalance').textContent = formatNumber(reconciledBalance);
        document.getElementById('unreconciledDifference').textContent = formatNumber(unreconciledDiff);
    }

    document.getElementById('addAddRow')?.addEventListener('click', () => {
        const template = document.getElementById('addRowTemplate');
        const newRow = template.cloneNode(true);
        newRow.style.display = '';
        newRow.id = 'addRow_' + Date.now();

        const amountInput = newRow.querySelector('.add-amount');
        amountInput.addEventListener('input', () => {
            const index = addRows.findIndex(r => r.id === newRow.id);
            if (index >= 0) {
                addRows[index].amount = amountInput.value;
            }
            calculateTotals();
        });

        const particularsInput = newRow.querySelector('.add-particulars');
        particularsInput.addEventListener('input', () => {
            const index = addRows.findIndex(r => r.id === newRow.id);
            if (index >= 0) {
                addRows[index].particulars = particularsInput.value;
            }
        });

        const detailsBtn = newRow.querySelector('.details-btn');
        detailsBtn.addEventListener('click', () => {
            currentRow = addRows.find(r => r.id === newRow.id);
            openDetailsModal();
        });

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'btn btn-sm btn-outline-danger';
        removeBtn.innerHTML = '<i class="bi bi-trash"></i>';
        removeBtn.addEventListener('click', () => {
            addRows = addRows.filter(r => r.id !== newRow.id);
            newRow.remove();
            calculateTotals();
        });

        const td = newRow.querySelector('td:last-child');
        td.querySelector('.d-flex').appendChild(removeBtn);

        template.parentNode.insertBefore(newRow, template.nextSibling);
        addRows.push({ id: newRow.id, particulars: '', amount: 0, description: '', file: null, fileName: '' });
    });

    document.getElementById('addLessRow')?.addEventListener('click', () => {
        const template = document.getElementById('lessRowTemplate');
        const newRow = template.cloneNode(true);
        newRow.style.display = '';
        newRow.id = 'lessRow_' + Date.now();

        const amountInput = newRow.querySelector('.less-amount');
        amountInput.addEventListener('input', () => {
            const index = lessRows.findIndex(r => r.id === newRow.id);
            if (index >= 0) {
                lessRows[index].amount = amountInput.value;
            }
            calculateTotals();
        });

        const particularsInput = newRow.querySelector('.less-particulars');
        particularsInput.addEventListener('input', () => {
            const index = lessRows.findIndex(r => r.id === newRow.id);
            if (index >= 0) {
                lessRows[index].particulars = particularsInput.value;
            }
        });

        const detailsBtn = newRow.querySelector('.details-btn');
        detailsBtn.addEventListener('click', () => {
            currentRow = lessRows.find(r => r.id === newRow.id);
            openDetailsModal();
        });

        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.className = 'btn btn-sm btn-outline-danger';
        removeBtn.innerHTML = '<i class="bi bi-trash"></i>';
        removeBtn.addEventListener('click', () => {
            lessRows = lessRows.filter(r => r.id !== newRow.id);
            newRow.remove();
            calculateTotals();
        });

        const td = newRow.querySelector('td:last-child');
        td.querySelector('.d-flex').appendChild(removeBtn);

        template.parentNode.insertBefore(newRow, template.nextSibling);
        lessRows.push({ id: newRow.id, particulars: '', amount: 0, description: '', file: null, fileName: '' });
    });

    const generalRemarkModal = new bootstrap.Modal(document.getElementById('generalRemarkModal'));
    const detailsModal = new bootstrap.Modal(document.getElementById('detailsModal'));

    document.getElementById('generalRemarkBtn')?.addEventListener('click', () => {
        document.getElementById('generalRemarkText').value = generalRemark;
        generalRemarkModal.show();
    });

    document.getElementById('saveGeneralRemark')?.addEventListener('click', () => {
        generalRemark = document.getElementById('generalRemarkText').value;
        generalRemarkModal.hide();
    });

    function openDetailsModal() {
        if (currentRow) {
            document.getElementById('detailsDescription').value = currentRow.description || '';
            document.getElementById('detailsFileInput').value = '';
            updateAttachedFilesList();
        }
        detailsModal.show();
    }

    function updateAttachedFilesList() {
        const filesList = document.getElementById('attachedFilesList');
        if (currentRow && currentRow.fileName) {
            filesList.innerHTML = `<div class="alert alert-info">File: ${currentRow.fileName}</div>`;
        } else {
            filesList.innerHTML = '';
        }
    }

    document.getElementById('saveDetails')?.addEventListener('click', async () => {
        if (!currentRow) return;

        currentRow.description = document.getElementById('detailsDescription').value;
        const fileInput = document.getElementById('detailsFileInput');
        const saveBtn = document.getElementById('saveDetails');
        const originalText = saveBtn.innerHTML;

        if (fileInput.files.length > 0) {
            const formData = new FormData();
            formData.append('file', fileInput.files[0]);

            try {
                saveBtn.disabled = true;
                saveBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Uploading...';

                const response = await fetch('/reconciliation/upload', {
                    method: 'POST',
                    body: formData
                });

                const data = await response.json();

                if (data.success) {
                    currentRow.fileName = data.file_name;
                    currentRow.storedName = data.stored_name;
                    currentRow.downloadUrl = data.download_url;
                    currentRow.file = null; // Clear the File object to avoid JSON issues

                    detailsModal.hide();
                } else {
                    alert('Upload failed: ' + data.message);
                }
            } catch (error) {
                console.error('Upload error:', error);
                alert('An error occurred during upload.');
            } finally {
                saveBtn.disabled = false;
                saveBtn.innerHTML = originalText;
            }
        } else {
            detailsModal.hide();
        }
    });

    document.getElementById('reconciliationForm')?.addEventListener('submit', async (e) => {
        e.preventDefault();

        const formData = {
            addRows: addRows,
            lessRows: lessRows,
            generalRemark: generalRemark
        };

        try {
            const response = await fetch('/submit-reconciliation', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(formData)
            });

            const data = await response.json();

            if (data.success) {
                alert('Reconciliation submitted successfully!');
                // window.location.href = '/customer_dashboard';
            } else {
                alert('Error: ' + data.message);
            }
        } catch (error) {
            console.error('Error:', error);
            alert('Error submitting reconciliation. Please try again.');
        }
    });

    calculateTotals(); n
});
