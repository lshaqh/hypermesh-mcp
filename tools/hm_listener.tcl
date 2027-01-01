# HyperMesh Tcl Listener Script
# Load: source "path/to/hm_listener.tcl"  or  hmopengl.exe -tcl "path/to/hm_listener.tcl"
# Listens on TCP port 47883, executes one-line Tcl commands and returns eval result.

set ::hm_listener_port 47883

proc hm_listener_start {{port 47883}} {
    set ::hm_listener_port $port
    if {[info exists ::hm_listener_server]} {
        catch {close $::hm_listener_server}
    }
    set ::hm_listener_server [socket -server hm_listener_accept $port]
    puts "HyperMesh MCP listener started on port $port"
}

proc hm_listener_accept {sock addr port} {
    fileevent $sock readable [list hm_listener_handle $sock]
}

proc hm_listener_handle {sock} {
    if {[eof $sock] || [catch {gets $sock line}]} {
        close $sock
        return
    }
    set line [string trim $line]
    if {$line eq ""} {
        puts $sock ""
        flush $sock
        return
    }

    # Execute command and capture result
    if {[catch {set result [eval $line]} err]} {
        puts $sock "ERROR: $err"
    } else {
        if {$result ne ""} {
            puts $sock $result
        } else {
            puts $sock ""
        }
    }
    flush $sock
}

proc hm_listener_stop {} {
    if {[info exists ::hm_listener_server]} {
        catch {close $::hm_listener_server}
        unset ::hm_listener_server
        puts "HyperMesh MCP listener stopped"
    }
}

hm_listener_start
