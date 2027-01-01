"""Reference Tcl listener script for HyperMesh.

Load this in HyperMesh's Tcl Console to enable MCP execution:
    source "path/to/hm_listener.tcl"

It creates a TCP server on port 47883 that accepts one-line Tcl commands
and returns results. This enables the MCP server to execute commands
in a running HyperMesh instance.
"""

# HyperMesh Tcl Listener Script
# Usage: source "path/to/hm_listener.tcl" in HyperMesh Tcl Console
# Listens on TCP port 47883, accepts one-line Tcl commands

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
    # Execute the Tcl command and capture output
    set result ""
    if {[catch {set result [eval $line]} err]} {
        puts $sock "ERROR: $err"
    } else {
        puts $sock $result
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

# Auto-start on source
hm_listener_start
