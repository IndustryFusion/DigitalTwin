/*
 * Copyright (c) 2026 IndustryFusion Foundation
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *   http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
import { Link } from './router'
import { useDataAccess } from './session'

/**
 * A link into the Data Explorer; greyed out, with the reason as its tooltip, for an operator who may not read the
 * factory's data.
 */
export default function ExplorerLink({ to, kind, className = '', title, children, onClick, ...rest }) {
  const { may, reason } = useDataAccess()
  if (may) return <Link to={to} kind={kind} className={className} title={title} onClick={onClick} {...rest}>{children}</Link>
  return (
    <span className={`${className} link--disabled`.trim()} aria-disabled="true" title={reason} {...rest}>
      {children}
    </span>
  )
}
