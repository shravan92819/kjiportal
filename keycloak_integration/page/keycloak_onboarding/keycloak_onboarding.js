frappe.pages['keycloak-onboarding'].on_page_load = function(wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Keycloak User Onboarding',
        single_column: true
    });

    page.main.html(`
    <div class="container mt-4">
        <div class="card mb-4">
            <div class="card-header bg-primary text-white">
                <h5 class="mb-0">Single User Onboarding</h5>
            </div>
            <div class="card-body">
                <p class="text-muted">Enter Employee Code to fetch from HR system and sync to Keycloak</p>
                <div class="row">
                    <div class="col-md-6">
                        <div class="input-group mb-2">
                            <input type="text" id="input-usercode" class="form-control form-control-lg"
                                placeholder="Enter Employee Code (e.g. 3581)">
                            <button class="btn btn-primary" id="btn-fetch-user">
                                Fetch &amp; Sync
                            </button>
                        </div>
                        <small class="text-muted">Name, designation, company auto-fetched from CubeHR</small>
                    </div>
                </div>
            </div>
        </div>

        <div class="card">
            <div class="card-header bg-primary text-white">
                <h5 class="mb-0">Bulk User Onboarding</h5>
            </div>
            <div class="card-body">
                <div class="row">
                    <div class="col-md-6">
                        <p class="text-muted">Enter multiple Employee Codes (one per line)</p>
                        <textarea id="input-bulk-codes" class="form-control" rows="8"
                            placeholder="3581&#10;3582&#10;3583&#10;5040"></textarea>
                        <button class="btn btn-primary mt-2" id="btn-bulk-fetch">
                            Fetch &amp; Sync All
                        </button>
                    </div>
                    <div class="col-md-6">
                        <div class="alert alert-info mt-4">
                            <strong>How it works:</strong><br><br>
                            1️⃣ Enter Employee Code(s)<br>
                            2️⃣ Click Fetch & Sync<br>
                            3️⃣ Details fetched from CubeHR automatically<br>
                            4️⃣ User created in Frappe<br>
                            5️⃣ User synced to Keycloak<br>
                            6️⃣ User can login via SSO ✅
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </div>
    `);

    // Single user fetch
    page.main.find('#btn-fetch-user').on('click', function() {
        var usercode = page.main.find('#input-usercode').val().trim();
        if (!usercode) {
            frappe.msgprint('Please enter a User Code');
            return;
        }
        frappe.call({
            method: 'keycloak_integration.utils_sync.sync_from_cubehr',
            args: { emp_codes_json: JSON.stringify([{emp_code: usercode}]) },
            freeze: true,
            freeze_message: 'Fetching from HR system and syncing to Keycloak...',
            callback: function(r) {
                if (r.message && r.message.status === 'success') {
                    var res = r.message.results;
                    frappe.msgprint({
                        title: 'Success ✅',
                        indicator: 'green',
                        message: `User onboarded!<br>Created: ${res.created} | Updated: ${res.updated} | Failed: ${res.failed}`
                    });
                    page.main.find('#input-usercode').val('');
                } else {
                    frappe.msgprint({
                        title: 'Error',
                        indicator: 'red',
                        message: r.message ? r.message.message : 'Unknown error'
                    });
                }
            }
        });
    });

    // Bulk fetch
    page.main.find('#btn-bulk-fetch').on('click', function() {
        var codes = page.main.find('#input-bulk-codes').val().trim();
        if (!codes) {
            frappe.msgprint('Please enter Employee Codes');
            return;
        }
        var emp_list = codes.split('\n').map(c => c.trim()).filter(c => c).map(c => ({emp_code: c}));
        frappe.call({
            method: 'keycloak_integration.utils_sync.sync_from_cubehr',
            args: { emp_codes_json: JSON.stringify(emp_list) },
            freeze: true,
            freeze_message: `Fetching ${emp_list.length} users from HR system...`,
            callback: function(r) {
                if (r.message && r.message.status === 'success') {
                    var res = r.message.results;
                    frappe.msgprint({
                        title: 'Bulk Sync Complete ✅',
                        indicator: 'green',
                        message: `Created: ${res.created}<br>Updated: ${res.updated}<br>Failed: ${res.failed}<br>Skipped: ${res.skipped}`
                    });
                } else {
                    frappe.msgprint({title: 'Error', indicator: 'red', message: r.message ? r.message.message : 'Unknown error'});
                }
            }
        });
    });

    // Enter key support
    page.main.find('#input-usercode').on('keypress', function(e) {
        if (e.which == 13) page.main.find('#btn-fetch-user').click();
    });
}
