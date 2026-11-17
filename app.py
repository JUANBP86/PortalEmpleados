"""Compatibility entry point; application modules live under portal/."""

from portal.application import *
from portal.routes.dashboard import health, home
from portal.routes.auth import (
    login,
    change_password,
    logout,
)
from portal.routes.admin import (
    manage_users,
    add_employee,
    deactivate_user,
    activate_user,
)
from portal.routes.employee import (
    employee_permissions,
    employee_incapacities,
    employee_service_requests,
    process_employee_service_request,
    employee_service_request_document,
    permission_support,
    incapacity_support,
)
from portal.routes.hr import (
    hr_employee_service_requests,
    hr_permissions,
    review_permission,
    hr_incapacities,
    review_incapacity,
)
from portal.routes.payroll import (
    payroll_employee_service_requests,
    payroll_permissions,
    process_payroll_permission,
    payroll_incapacities,
    process_payroll_incapacity,
    payroll_summary,
)
from portal.routes.reports import hr_reports
from portal.routes.errors import (
    request_too_large,
    forbidden,
    not_found,
    bad_request,
    internal_error,
)


if __name__ == "__main__":
    main()
